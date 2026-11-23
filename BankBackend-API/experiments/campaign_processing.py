"""Explicit campaign admission, bank-only preparation and descriptive data-quality reports."""
import json
import math
import os
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from datetime import datetime, timedelta, timezone

from experiments.archive import read_jsonl
from experiments.collection_campaign import (BATCH_LOCK, LOCK, campaign_path, file_hash, read,
    require, verify_campaign, verify_plan)
from experiments.engine import source_snapshot, utc
from experiments.protocol import REPO, atomic_json, build_plan, digest, percentile

OUTPUTS = REPO / "datasets/collections"


def admit(paths, exclusions=None):
    require(paths and not LOCK.exists() and not BATCH_LOCK.exists(), "Need explicit campaigns and an idle experiment environment")
    exclusions = {} if exclusions is None else exclusions
    require(isinstance(exclusions, dict) and all(type(n) is int and n > 0 and
        isinstance(reason, str) and reason.strip() for n, reason in exclusions.items()),
        "Exclusions need positive session ordinals and non-empty technical review reasons")
    require(not exclusions or len(paths) == 1, "Review one failed campaign at a time")
    campaigns, sessions, hashes, images, sources = [], [], defaultdict(list), set(), set()
    for path in paths:
        path = campaign_path(path)
        verified = verify_campaign(path)
        plan, state = verify_plan(path), read(path / "state.json")
        require(plan.get("recipe_version") in {2, 3}, "Use version-2/3 campaigns; historical captures remain separate")
        entry = {"path": str(path), "plan_sha256": file_hash(path / "campaign.json"),
            "state_sha256": file_hash(path / "state.json"), "profile": plan["profile"]}
        if plan.get("recipe_version") == 3:
            entry.update(recipe_version=3, collection_day=plan["collection_day"])
        if exclusions:
            require(verified["integrity_passed"] and state["status"] == "failed" and not state.get("active_run_path"),
                "Technical review requires a sealed, inactive failed campaign")
            failed = {row["ordinal"] for row in state["sessions"] if not row["passed"]}
            # Recipe 3 stops at the first technical failure. A sealed prefix
            # may retain earlier complete process blocks; missing later rows
            # must be explicit, and incomplete blocks are still rejected below.
            partial_balanced = (plan.get("recipe_version") == 3 and
                len(state["sessions"]) < len(plan["design"]) and failed == {len(state["sessions"])})
            require(len(state["sessions"]) == len(plan["design"]) or partial_balanced,
                "Review requires every planned session to have a sealed attempt, or a balanced prefix ending at its first failure")
            require(set(exclusions) == failed, "Exclude exactly the technically failed sessions; successful sessions cannot be cherry-picked")
            entry["technical_review"] = {"original_status": state["status"],
                "policy": "Keep every technically accepted session in its original role; exclude only explicitly reviewed technical failures; never change the campaign",
                "admitted_ordinals": [r["ordinal"] for r in state["sessions"] if r["passed"]],
                "excluded_sessions": [{"ordinal": r["ordinal"], "run_path": r["run_path"],
                    "role": r["role"], "scenario": r["scenario"], "reason": exclusions[r["ordinal"]],
                    "manifest_sha256": r["manifest_sha256"], "seal_sha256": r["seal_sha256"],
                    "technical_quality_sha256": file_hash(path / f"technical-quality-{r['ordinal']:03d}.json")}
                    for r in state["sessions"] if not r["passed"]]}
            if plan.get("recipe_version") == 3:
                entry["technical_review"].update(planned_sessions=len(plan["design"]), attempted_sessions=len(state["sessions"]),
                    unattempted_ordinals=[r["ordinal"] for r in plan["design"][len(state["sessions"]):]],
                    incomplete_daily_design=len(state["sessions"]) < len(plan["design"]))
        else:
            require(verified["ready_for_review"], "Only completed campaigns can be prepared without an explicit technical review")
        campaigns.append(entry)
        images.add(digest(state["stack_images"]))
        sources.add(plan["source"]["fingerprint"])
        for item in state["sessions"]:
            if item["ordinal"] in exclusions:
                continue
            require(item["passed"], "A technically failed session cannot be admitted")
            run = Path(item["run_path"])
            doc = read(run / "manifest.json")
            identity = doc["run_id"]
            require(identity not in {r["run_id"] for r in sessions}, "Duplicate run selected")
            row = {**item, "run_id": identity, "campaign": str(path), "config": doc["config"],
                "measurement_start_unix_ns": doc["measurement_start_unix_ns"]}
            hashes[digest(build_plan(doc["config"]))].append(row)
            sessions.append(row)
    require(sessions, "No technically accepted sessions remain")
    require(len(images) == 1 and len(sources) == 1, "Different source/image cohorts must be prepared separately")
    pairs = defaultdict(list)
    for row in sessions:
        if row["config"].get("comparison_group"):
            pairs[row["config"]["comparison_group"]].append(row)
    require(all(len(rows) == 2 and {r["condition"] for r in rows} == {"control", "treatment"}
        for rows in pairs.values()), "Incomplete matched pair; collect a separate complete pair before preparation")
    blocks = defaultdict(list)
    for row in sessions:
        if row.get("recipe_version") == 3:
            blocks[row["config"]["lifecycle_group"]].append(row)
    require(all(len(rows) == 2 and [r["condition"] for r in rows] == ["fresh", "continuing"] and len({r["role"] for r in rows}) == 1
        for rows in blocks.values()), "Incomplete or cross-role balanced process block")
    duplicate_groups = []
    for checksum, rows in hashes.items():
        if len(rows) < 2:
            continue
        require(len({r["role"] for r in rows}) == 1, "Identical workload crossed training/validation roles")
        intentional = len(rows) == 2 and rows[0]["config"].get("comparison_group") and len({r["config"].get("comparison_group") for r in rows}) == 1
        duplicate_groups.append({"sha256": checksum, "sessions": [r["run_id"] for r in rows],
            "intentional_matched_pair": bool(intentional), "warning": None if intentional else "Repeated workload is not new workload diversity"})
    return campaigns, sessions, duplicate_groups


def describe(values):
    values = [float(x) for x in values if x is not None and math.isfinite(x)]
    return {"observed": len(values), "minimum": min(values) if values else None,
        "maximum": max(values) if values else None, "mean": statistics.fmean(values) if values else None,
        "stddev": statistics.pstdev(values) if values else None,
        "constant": bool(values) and min(values) == max(values)}


def feature_quality(features):
    import pyarrow.parquet as pq
    windows = pq.read_table(features / "windows.parquet").to_pylist()
    matrix = pq.read_table(features / "bank-matrix.parquet").to_pylist()
    index = {(r["session_id"], r["service"], r["window_index"]): r for r in windows}
    names = read(features / "manifest.json")["policy"]["bank_candidate_features"]
    groups = defaultdict(lambda: {"windows": 0, "scoring_eligible": 0, "fitting_eligible": 0, "values": defaultdict(list)})
    for row in matrix:
        window = index[(row["session_id"], row["service"], row["window_index"])]
        group = groups[(window["partition"], row["service"])]
        group["windows"] += 1
        group["scoring_eligible"] += window["eligible_for_bank_scoring"]
        group["fitting_eligible"] += window["eligible_for_bank_fitting"]
        for name in names:
            group["values"][name].append(row[name])
    result = []
    for (role, service), group in sorted(groups.items()):
        stats = {name: {**describe(values), "missing": sum(x is None for x in values)} for name, values in group.pop("values").items()}
        result.append({"role": role, "service": service, **group, "features": stats})
    return result


def pair_effects(sessions):
    grouped, results = defaultdict(list), []
    for row in sessions:
        if row["config"].get("comparison_group"):
            grouped[row["config"]["comparison_group"]].append(row)
    for identity, rows in grouped.items():
        require(len(rows) == 2 and {r["condition"] for r in rows} == {"control", "treatment"}, "Incomplete matched pair")
        statistics_by_condition = {}
        for row in rows:
            window = row["config"]["comparison_window"]
            begin, end = window["start_seconds"]*10**9, (window["start_seconds"]+window["duration_seconds"])*10**9
            requests = [r for r in read_jsonl(Path(row["run_path"]) / "requests.jsonl") if begin <= r["offset_ns"] < end]
            latencies = [r["latency_ns"]/1e6 for r in requests]
            statistics_by_condition[row["condition"]] = {"requests": len(requests),
                "http_error_fraction": sum(r["http_status"] >= 500 for r in requests)/len(requests) if requests else None,
                "client_p50_ms": percentile(latencies, .5), "client_p95_ms": percentile(latencies, .95)}
        a, b = statistics_by_condition["control"], statistics_by_condition["treatment"]
        gap = abs(rows[0]["measurement_start_unix_ns"]-rows[1]["measurement_start_unix_ns"])/1e9
        results.append({"comparison_group": identity, "scenario": rows[0]["paired_scenario"],
            "measurements": statistics_by_condition, "measurement_start_gap_seconds": gap,
            "long_gap_warning": gap > 1800, "observed_differences": {
                name: b[name]-a[name] if b[name] is not None and a[name] is not None else None
                for name in ("http_error_fraction", "client_p50_ms", "client_p95_ms")},
            "interpretation": "Scheduled-window descriptive contrast; not statistical significance, online delay or per-service causal proof"})
    return results


def verify_processed(output):
    from ml_data.features import verify_features
    from ml_data.prepare import verify_prepared
    output = Path(output).resolve()
    record = read(output / "processing.json")
    require(file_hash(output / "processing.json") == read(output / "processing-seal.json")["processing_sha256"], "Processing manifest checksum mismatch")
    require(record["status"] == "completed", "Preparation is incomplete")
    require(all((output / name).resolve().is_relative_to(output) and file_hash(output / name) == value
        for name, value in record["outputs_sha256"].items()), "Processed evidence checksum mismatch")
    return {"passed": True, "prepared": verify_prepared(output / "prepared"),
        "features": verify_features(output / "features"), "quality_report": str(output / "quality.md"),
        "model_fitted": False, "final_blind_test": False}


def process_campaigns(paths, output=None, exclusions=None):
    campaigns, sessions, duplicates = admit(paths, exclusions)
    return _process_admitted(campaigns,sessions,duplicates,output,exclusions)


def _process_admitted(campaigns, sessions, duplicates, output=None, exclusions=None, cohort_bridge=None):
    suffix = "-reviewed" if exclusions else "-joined" if len(campaigns) > 1 else ""
    output = Path(output).resolve() if output else OUTPUTS / (Path(campaigns[0]["path"]).name+suffix)
    require(output.is_relative_to(OUTPUTS.resolve()) and output != OUTPUTS.resolve(), "Output must be under datasets/collections")
    if output.exists():
        require(read(output / "processing.json")["campaigns"] == campaigns, "Output belongs to another selection")
        require(read(output / "processing.json").get("cohort_bridge") == cohort_bridge, "Output belongs to another cohort bridge")
        return verify_processed(output)
    # Hold the existing environment lock during offline work as well: no concurrent measurements.
    BATCH_LOCK.parent.mkdir(parents=True, exist_ok=True)
    owner = {"kind": "collection-campaign", "phase": "processing", "pid": os.getpid(), "study_path": campaigns[0]["path"]}
    with BATCH_LOCK.open("x", encoding="utf-8") as file:
        json.dump(owner, file)
        file.flush()
        os.fsync(file.fileno())
    record = {"schema": "bank-campaign-processing/1.0", "status": "preparing", "started_at_utc": utc(),
        "campaigns": campaigns, "selected_runs": [r["run_path"] for r in sessions], "model_fitted": False,
        "model_scored": False, "final_blind_test": False, "labels_used_as_features": False}
    if cohort_bridge is not None:
        record["cohort_bridge"] = cohort_bridge
    try:
        require(not LOCK.exists(), "A measurement acquired the environment concurrently")
        output.mkdir(parents=True, exist_ok=False)
        atomic_json(output / "processing.json", record)
        if exclusions:
            atomic_json(output / "selection.json", {"schema": "bank-reviewed-selection/1.0",
                "campaigns": campaigns, "admitted_sessions": [{"ordinal": r["ordinal"], "run_id": r["run_id"],
                    "run_path": r["run_path"], "role": r["role"], "scenario": r["scenario"]} for r in sessions],
                "campaign_rewritten": False, "selection_uses_model_performance": False})
        record["source"] = source_snapshot(output / "processing-sources.zip")
        if cohort_bridge is not None:
            require(record["source"]["fingerprint"] == cohort_bridge["source_compatibility"]["completion_fingerprint"],
                "Processing source changed since the completion plan")
        from ml_data.prepare import build, verify_prepared
        from ml_data.features import build_features, verify_features
        prepared = build(output / "prepared", REPO.parent / "research", [Path(r["run_path"]) for r in sessions], include_rcaeval=False)
        require(len(prepared["sessions"]) == len(sessions) and not prepared["rejected_bank_sessions"], "Preparation silently omitted a selected session")
        verify_prepared(output / "prepared")
        build_features(output / "prepared", output / "features")
        checks = verify_features(output / "features")
        feature_report = feature_quality(output / "features")
        effects = pair_effects(sessions)
        roles = Counter(r["role"] for r in sessions)
        quality = {"schema": "bank-campaign-quality/1.0", "technical_integrity_passed": True,
            "roles": dict(roles), "sessions": len(sessions), "dates_utc": sorted({
                read(Path(r["run_path"]) / "manifest.json")["created_at_utc"][:10] for r in sessions}),
            "coverage": dict(Counter(f"{r['role']}|{r['scenario']}|{r['traffic_pattern']}|{r['config']['workload_mix']}" for r in sessions)),
            "workload_duplicates": duplicates, "feature_quality": feature_report, "paired_observations": effects,
            "contains_training_and_validation": roles["train_candidate"] > 0 and roles["validation"] > 0,
            "training_eligible_windows": sum(r["fitting_eligible"] for r in feature_report),
            "prototype_readiness": read(output / "features/readiness.json"),
            "warnings": ["Rows/windows from one session are correlated; matched pairs share workload and host/day",
                "Only this five-service/two-account host environment is represented; no production generalization claim",
                "Missing observations and constant healthy features are retained; review coverage before model changes",
                "Source service is the intervention label, not proof of every technical root cause",
                "No CPU/memory/network dependency-failure or telemetry-masking coverage in this recipe"],
            "sufficient_for_final_research": False, "model_performance_measured": False}
        if exclusions:
            quality["technical_review"] = campaigns[0]["technical_review"]
            quality["warnings"].append("Original campaign remains failed; this report covers only its explicitly reviewed technical subset")
        if cohort_bridge is not None:
            quality["completed_day"] = cohort_bridge
            quality["warnings"].append("One explicitly reconciled original/completion day; this is not an independent second-day replication")
        if any(r.get("recipe_version") == 3 for r in sessions):
            local_dates = sorted({datetime.fromisoformat(read(Path(r["run_path"]) / "manifest.json")["created_at_utc"]).astimezone(
                timezone(timedelta(hours=3))).date().isoformat() for r in sessions})
            quality["balanced_collection"] = {
                "planned_day_indices": sorted({r["collection_day"] for r in sessions if r.get("recipe_version") == 3}),
                "observed_calendar_dates_istanbul": local_dates,
                "process_groups_by_role": {role: len({r["config"]["lifecycle_group"] for r in sessions if r["role"] == role}) for role in roles},
                "runtime_coverage": dict(Counter(f"{r['role']}|{r['condition']}" for r in sessions if r.get("recipe_version") == 3)),
                "coverage": dict(Counter(f"{r['role']}|{r['traffic_pattern']}|{r['config']['workload_mix']}" for r in sessions if r.get("recipe_version") == 3)),
                "independence": "Two consecutive captures share a process block; collection-day index is not proof of independent days"}
            quality["warnings"].append("Fresh/continuing captures in a block use different preceding workloads; no isolated causal uptime-effect claim")
            if len(quality["balanced_collection"]["planned_day_indices"]) > 1 and len(local_dates) == 1:
                quality["warnings"].append("Multiple day indices were collected on one actual calendar date")
        atomic_json(output / "quality.json", quality)
        lines = ["# Veri kalite ve kullanilabilirlik raporu", "", f"Teknik butunluk gecti; oturum: {len(sessions)}; roller: {dict(roles)}.",
            "", "Parquet ve nedensel ozellikler hazir. Model egitilmedi; nihai veri yeterliligi/ML basarisi iddiasi yok.",
            "", "| Rol | Servis | Pencere | Skorlanabilir | Fit'e uygun |", "|---|---|---:|---:|---:|"]
        lines += [f"| {r['role']} | {r['service']} | {r['windows']} | {r['scoring_eligible']} | {r['fitting_eligible']} |" for r in feature_report]
        lines += ["", "Ozellik bazinda eksik/sabit degerler, kosul kapsami ve eslenmis kontrol farklari quality.json icindedir.", ""]
        if "balanced_collection" in quality:
            lines += ["Planli gun indeksleri: "+str(quality["balanced_collection"]["planned_day_indices"]),
                "Gercek Istanbul tarihleri: "+str(quality["balanced_collection"]["observed_calendar_dates_istanbul"]),
                "Rol basina surec gruplari: "+str(quality["balanced_collection"]["process_groups_by_role"]), ""]
        lines += ["- "+warning for warning in quality["warnings"]]
        (output / "quality.md").write_text("\n".join(lines)+"\n", encoding="utf-8")
        record.update(status="completed", finished_at_utc=utc(), checks=checks)
        record["outputs_sha256"] = {file.relative_to(output).as_posix(): file_hash(file) for file in output.rglob("*") if file.is_file() and file.name != "processing.json"}
        atomic_json(output / "processing.json", record)
        atomic_json(output / "processing-seal.json", {"processing_sha256": file_hash(output / "processing.json")})
        return verify_processed(output)
    except BaseException as error:
        record.update(status="failed", error=str(error))
        if output.exists():
            atomic_json(output / "processing.json", record)
        raise
    finally:
        require(read(BATCH_LOCK) == owner, "Processing lock ownership changed")
        BATCH_LOCK.unlink()
