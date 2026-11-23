"""Preregister, collect, verify and prepare matched CPU-quota development data."""

from collections import Counter
from pathlib import Path
import json
import os
import random
import sys
import time
import uuid
import zipfile

from experiments import collection_campaign as legacy
from experiments.archive import read_jsonl
from experiments import cpu_counter_pilot as counter_pilot, healthy_quota, capacity_check, host_observation
from experiments.collection_design import MIXES
from experiments.cpu_quota import COMPOSE, DOCKER_CONTEXT, CpuRunner, kernel_baseline, restore
from experiments.engine import command, recover as recover_run, source_snapshot, stack_snapshot, utc, validate
from experiments.fault_study import BATCH_LOCK, EXPECTED_DB, database_state
from experiments.healthy_repeats import ensure_ready
from experiments.matched_pilot import isolate_spool, model_binding
from experiments.protocol import CONTROL, LOCK, REPO, RUNS, SERVICES, atomic_json, build_plan, digest, load_config, percentile
from ml_models import two_day_inputs as inputs
from ml_models.v2_training import process_alive

read, require, file_hash = legacy.read, legacy.require, legacy.file_hash
STUDIES = REPO / "experiments/studies"
OUTPUTS = REPO / "datasets/collections"
SPEC = REPO / "experiments/designs/cpu-quota-study-v1.json"
SCHEMA = "bank-cpu-quota-study/1.0"


def standalone_controls(spec):
    return bool(spec.get("healthy_quota_day") or spec.get("capacity_check"))


def design(spec, seed, check=False, check_target=None):
    if spec.get("capacity_check"):
        require(not check, "Capacity screening uses control captures")
        return capacity_check.design(spec, seed)
    if spec.get("healthy_quota_day"):
        require(not check, "Healthy quota collection does not inject faults")
        return healthy_quota.design(spec, seed)
    rng = random.Random(seed)
    rows = []
    cases = spec["cases"]
    if check:
        for case in (c for c in cases if c["dose"] == "strong" and (check_target is None or c["target"] == check_target)):
            case_id = case["target"] + "-" + case["dose"]
            rows.append({"ordinal": len(rows) + 1, "case": case, "condition": "treatment",
                "pair_id": case_id + "-check", "seed": rng.randrange(2**31), "repetition": 0})
        return rows
    control_first = {case["target"] + case["dose"]: rng.choice((True, False)) for case in cases}
    used_seeds = set(spec.get("excluded_workload_seeds", []))
    for repetition in range(1, spec["repetitions_per_case"] + 1):
        shuffled = list(cases)
        rng.shuffle(shuffled)
        for case in shuffled:
            case_id = case["target"] + "-" + case["dose"]
            seed_for_pair = rng.randrange(2**31)
            while seed_for_pair in used_seeds:
                seed_for_pair = rng.randrange(2**31)
            used_seeds.add(seed_for_pair)
            order = ("control", "treatment") if control_first[case["target"] + case["dose"]] == bool(repetition % 2) else ("treatment", "control")
            for condition in order:
                rows.append({"ordinal": len(rows) + 1, "case": case, "condition": condition,
                    "pair_id": f"{case_id}-rep-{repetition}", "seed": seed_for_pair, "repetition": repetition})
    require(len({r["seed"] for r in rows}) == len(rows) // 2, "Duplicate pair seed")
    return rows


def config_for(spec, row, name, check=False):
    target = row["case"]["target"]
    rate = row["case"].get("rate", spec["rate"])
    mix = row["case"].get("mix", spec["mix"])
    scenario = row["pair_id"]
    timing = spec["short_check"] if check else spec
    duration, window = timing["measurement_seconds"], timing["comparison_window"]
    config = {"schema": "bank-experiment/1.0", "name": f"cpu-{row['ordinal']:02d}-{target}-{row['condition']}",
        "seed": row["seed"], "warmup_seconds": spec["warmup_seconds"], "warmup_lead_in_seconds": spec["warmup_lead_in_seconds"],
        "duration_seconds": duration, "max_in_flight": spec.get("max_in_flight", 32), "max_dispatch_lag_ms": 250, "arrival_process": "jittered",
        "mix": MIXES[mix], "traffic": [{"start_seconds": 0, "end_seconds": duration, "rps": rate}],
        "cpu_target": target, "partition": "development_only", "purpose": "matched_cpu_quota_v1",
        "lifecycle_group": f"{name}:capture-{row['ordinal']:02d}", "lifecycle_condition": "fresh",
        "workload_family": str(rate), "workload_mix": mix,
        "comparison_group": None if check else name + ":" + scenario, "comparison_condition": row["condition"], "comparison_window": window,
        "fault": {**window, "kind": "cpu_quota", "target": target, "quota_us": row["case"]["quota_us"]} if row["condition"] == "treatment" else None}
    if spec.get("accept_zero_cpu_pressure") and config["fault"]:
        config["accept_zero_cpu_pressure"] = True
    if "nominal_quota_us" in row["case"]:
        config["nominal_quota_us"] = row["case"]["nominal_quota_us"]
        if standalone_controls(spec):
            return healthy_quota.configure(config, row, rate)
        if row["repetition"] == 2 and not (spec.get("stable_faults") or spec.get("constant_nominal_rate")):
            low = spec["nominal_low_rate"]
            rates = (low, rate, low, rate, rate, low, rate)
            config["traffic"] = [{"start_seconds": i * 30, "end_seconds": (i + 1) * 30, "rps": r}
                                 for i, r in enumerate(rates)]
            config["workload_family"] = f"{low}-{rate}-variable"
    return config


def plan_path(path):
    return inputs.confined(path, STUDIES)


def complete_prefix(rows, single=False):
    for index, row in enumerate(rows):
        if not row["passed"] and not (single and row.get("disposition") == "quarantined_http_5xx"):
            return index if single else index - index % 2
    return len(rows) if single else len(rows) - len(rows) % 2


def capture_source(plan, ordinal):
    return (plan.get("continuation") or {}).get("inherited_sources", {}).get(str(ordinal), plan["source"]["fingerprint"])


def revised_transfer_spec(spec):
    quotas = {c["target"]: c.get("nominal_quota_us") for c in spec["cases"]}
    require(spec.get("nominal_pilot") and quotas.get("bank-transfer") == 12000,
        "This nominal revision requires the original Transfer baseline")
    cases = [{**c, "nominal_quota_us": 20000} if c["target"] == "bank-transfer" else c for c in spec["cases"]]
    return {**spec, "cases": cases}


def continuation_parent(path, plan, spec):
    proof = plan.get("continuation")
    if proof is None:
        return None, None
    parent = plan_path(proof["path"])
    require(parent != path and not plan["check_only"], "Invalid CPU continuation parent")
    require(file_hash(parent / "study.json") == proof["study_sha256"] and
        file_hash(parent / "collection.json") == proof["collection_sha256"] and
        file_hash(parent / "collection-seal.json") == proof["collection_seal_sha256"], "Original CPU evidence changed")
    parent_plan, state = read(parent / "study.json"), read(parent / "collection.json")
    parent_spec = read(parent / "design.json")
    reviewed = proof.get("reviewed_response_exclusions", [])
    require(len(set(reviewed)) == len(reviewed) and
        (not reviewed or standalone_controls(parent_spec)), "Invalid reviewed response exclusions")
    require(set(reviewed) <= {r["ordinal"] for r in state["sessions"] if not r["passed"]},
        "Reviewed exclusions must refer to failed original sessions")
    if reviewed:
        state = {**state, "sessions": [{**r, "disposition": "quarantined_http_5xx"}
                 if r["ordinal"] in reviewed else r for r in state["sessions"]]}
    count = proof["inherited_sessions"]
    require(state["status"] in {"failed", "interrupted"} and not parent_plan["check_only"] and
        0 <= count <= len(plan["rows"]) and count == complete_prefix(state["sessions"], standalone_controls(parent_spec)),
        "CPU continuation prefix differs")
    revised = proof.get("revision") == "transfer_nominal_20000"
    expected_spec = revised_transfer_spec(parent_spec) if revised else parent_spec
    expected_rows = design(expected_spec, parent_plan["seed"]) if revised else parent_plan["rows"]
    require(expected_rows[:count] == parent_plan["rows"][:count] and plan["rows"] == expected_rows
        and plan["workloads_sha256"] == parent_plan["workloads_sha256"] and plan["model"] == parent_plan["model"]
        and spec == expected_spec, "CPU continuation design differs")
    require(proof["inherited_sources"] == {str(n): capture_source(parent_plan, n) for n in range(1, count + 1)},
        "Inherited CPU source inventory differs")
    return parent, state


def create_continuation(parent, revise_transfer=False):
    parent = plan_path(parent)
    require(not LOCK.exists() and not BATCH_LOCK.exists(), "An experiment owns the stack")
    checked = verify(parent)
    require(checked["status"] in {"failed", "interrupted"} and not checked["active_run"] and not checked["check_only"],
        "Only a stopped matched CPU package without unresolved cleanup can continue")
    old, spec = verify_plan(parent)
    state = read(parent / "collection.json")
    single = standalone_controls(spec)
    reviewed = []
    if single:
        sessions = []
        for row in state["sessions"]:
            if not row["passed"] and not row.get("disposition"):
                run = Path(row["run_path"])
                if response_only_quarantine(row, spec, read(run / "manifest.json"), validate(run)):
                    row = {**row, "disposition": "quarantined_http_5xx"}
                    reviewed.append(row["ordinal"])
            sessions.append(row)
        state = {**state, "sessions": sessions}
    count = complete_prefix(state["sessions"], single)
    require(count <= len(old["rows"]), "CPU package contains more records than its design")
    if revise_transfer:
        spec = revised_transfer_spec(spec)
        require(design(spec, old["seed"])[:count] == old["rows"][:count],
            "Accepted Transfer pairs cannot be carried into a different nominal quota")
    label = "healthy-quota-continuation" if single else "cpu-continuation"
    name = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + f"-{label}-" + uuid.uuid4().hex[:8]
    path = STUDIES / name
    path.mkdir()
    source = source_snapshot(path / "sources.zip")
    previous, current = old["source"]["files_sha256"], source["files_sha256"]
    changes = {n: {"before": previous.get(n), "after": current.get(n)}
        for n in sorted(previous.keys() | current.keys()) if previous.get(n) != current.get(n)}
    allowed = {"experiments/cpu_study.py", "scripts/cpu_study.py", "scripts/Collect-CpuStudy.ps1",
        "experiments/cpu_counter_pilot.py", "experiments/matched_pilot.py",
        "experiments/tests/test_cpu_study.py", "experiments/healthy_quota.py", "experiments/capacity_check.py",
        "experiments/host_observation.py"}
    if spec.get("nominal_pilot"):
        allowed.add("experiments/cpu_quota.py")
    if single:
        allowed.add("ml_models/cpu_study_evaluation.py")
    require(changes.keys() <= allowed, "CPU capture or model source changed outside continuation packaging")
    require(old["model"] == model_binding() and old["runtime"] == legacy.runtime(), "Original CPU runtime or frozen model differs")
    proof = {"path": str(parent), "study_sha256": file_hash(parent / "study.json"),
        "collection_sha256": file_hash(parent / "collection.json"),
        "collection_seal_sha256": file_hash(parent / "collection-seal.json"),
        "inherited_sessions": count, "inherited_sources": {str(n): capture_source(old, n) for n in range(1, count + 1)},
        "source_packaging_changes": changes,
        "reviewed_response_exclusions": reviewed,
        "excluded_attempts": [{"ordinal": r["ordinal"], "run_path": r["run_path"], "passed": r["passed"],
            "seal_sha256": r["seal_sha256"]} for r in state["sessions"][count:]]}
    plan = {**old, "source": source, "created_at_utc": utc(), "continuation": proof}
    if revise_transfer:
        proof["revision"] = "transfer_nominal_20000"
        plan["rows"] = design(spec, old["seed"])
    atomic_json(path / "design.json", spec)
    for row in plan["rows"]:
        file = f"session-{row['ordinal']:03d}.json"
        config = load_config(parent / file) if row["ordinal"] <= count else config_for(spec, row, name)
        atomic_json(path / file, config)
    atomic_json(path / "study.json", plan)
    atomic_json(path / "plan-seal.json", {file.name: file_hash(file) for file in path.iterdir()})
    save(path, {"status": "paused", "sessions": state["sessions"][:count], "plan_sha256": file_hash(path / "study.json"),
        "invocations": [], "pause_reason": "linked_continuation_ready"})
    preserved = {"preserved_sessions": count} if single else {"preserved_pairs": count // 2}
    return {**verify(path), "next_session": count + 1, **preserved, "traffic_started": False}


def check_evidence(paths, spec, current_source):
    packaging = {"experiments/cpu_study.py", "experiments/designs/cpu-quota-study-v1.json",
        "experiments/tests/test_cpu_study.py", "scripts/cpu_study.py", "scripts/Collect-CpuStudy.ps1",
        "experiments/cpu_counter_pilot.py", "experiments/matched_pilot.py", "experiments/cpu_quota.py",
        "experiments/healthy_quota.py", "experiments/capacity_check.py", "experiments/host_observation.py"}
    wanted = {c["target"]: {k: v for k, v in c.items() if k != "nominal_quota_us"}
              for c in spec["cases"] if c["dose"] == "strong"}
    found, bindings = set(), []
    for value in paths:
        checked = plan_path(value)
        verification = verify(checked)
        require(verification["check_only"] and verification["status"] in {"completed", "failed"}, "Expected a stopped CPU check")
        historical = read(checked / "study.json")
        source = historical["source"]["files_sha256"]
        require({n: h for n, h in source.items() if n not in packaging}
            == {n: h for n, h in current_source["files_sha256"].items() if n not in packaging}, "CPU check used different execution source")
        ordinals = []
        for row in read(checked / "collection.json")["sessions"]:
            target = row["case"]["target"]
            if row["passed"] and row["case"] == wanted.get(target):
                config = load_config(checked / f"session-{row['ordinal']:03d}.json")
                require(config == config_for(spec, row, checked.name, True), "Accepted CPU check used different workload or timing")
                require(target not in found, "Duplicate CPU check target")
                found.add(target)
                ordinals.append(row["ordinal"])
        if ordinals:
            bindings.append({"path": str(checked), "ordinals": ordinals, "study_sha256": file_hash(checked / "study.json"),
                "collection_seal_sha256": file_hash(checked / "collection-seal.json")})
    require(found == set(wanted), "Accepted live CPU check required for every registered target")
    return bindings


def healthy_evidence(day, calibration_path, source):
    def bind(path):
        checked = verify(path)
        require(checked["status"] == "completed", "Healthy quota reference is incomplete")
        state = read(path / "collection.json")
        proof = {"path": str(path), "sha256": {name: file_hash(path / name)
            for name in ("study.json", "collection.json", "collection-seal.json")}}
        return state["sessions"], proof

    nominal, evidence = bind(STUDIES / healthy_quota.REFERENCE)
    require({r["case"]["target"]: r["case"]["nominal_quota_us"] for r in nominal if r["condition"] == "control"}
        == healthy_quota.QUOTAS, "Accepted nominal pilot quotas differ")
    result = {"nominal_pilot": evidence}
    if day == 2:
        require(calibration_path is not None, "Day 2 requires the completed Day 1 path")
        prior = plan_path(calibration_path)
        sessions, proof = bind(prior)
        require(len(sessions) == 12 and all(r.get("analysis_role") == "calibration" and r.get("collection_day") == 1 for r in sessions),
            "Day 1 selection differs")
        require(read(prior / "study.json")["source"]["fingerprint"] == source["fingerprint"], "Day 1 source cohort differs")
        latest = max(read(Path(r["run_path"]) / "manifest.json")["capture_end_unix_ns"] for r in sessions)
        last_date = healthy_quota.local_date(latest)
        require(healthy_quota.local_date() > last_date, "Day 2 must start on a later Istanbul calendar date than Day 1")
        proof["last_capture_date_istanbul"] = last_date.isoformat()
        proof["seeds"] = [r["seed"] for r in sessions]
        result["calibration"] = proof
    return result


def create(check=False, check_paths=(), check_target=None, observe_counters=False, nominal_pilot=False,
           healthy_day=None, calibration_path=None, capacity=False, baseline_path=None, baseline_warmup=None,
           dose_check=False, confirmation_path=None):
    require(not LOCK.exists() and not BATCH_LOCK.exists(), "An experiment owns the stack")
    spec = read(SPEC)
    require(spec["schema"] == SCHEMA and spec["partition"] == "development_only", "CPU design scope differs")
    require(check or check_paths or healthy_day in healthy_quota.ROLES or capacity or baseline_path or confirmation_path,
        "A verified live CPU check or capacity baseline is required")
    dose_evidence = None
    if confirmation_path is not None:
        require(not check and not dose_check and not capacity and healthy_day is None and baseline_path is None,
            "Dose confirmation needs a separate package")
        dose_path = plan_path(confirmation_path)
        dose_checked = verify(dose_path)
        dose_plan, dose_spec = verify_plan(dose_path)
        require(dose_spec.get("dose_check") and dose_checked["status"] == "completed" and dose_checked["accepted"] == 4,
            "The dose pilot must have two accepted pairs")
        dose_state = read(dose_path / "collection.json")
        evaluated = inputs.confined(REPO / "models/runs" / (dose_path.name + "-evaluation"), REPO / "models/runs")
        evaluation = inputs.verify_files(evaluated, "bank-cpu-study-evaluation/1.0", "completed")
        require(evaluation["collection_sha256"] == file_hash(dose_path / "collection.json")
                and evaluation["processing_sha256"] == file_hash(OUTPUTS / dose_path.name / "processing.json"),
                "Dose evaluation belongs to another collection")
        dose_summary = capacity_check.dose_report(read(evaluated / "metrics.json"), dose_state["sessions"])
        require(dose_summary == read(dose_path / "dose-report.json") and dose_summary["status"] == "dose_found",
            "The pilot did not identify a qualified dose")
        dose_evidence = {"path": str(dose_path), "selected_quota_us": dose_summary["selected_quota_us"],
            "seeds": sorted({r["seed"] for r in dose_state["sessions"]}),
            "sha256": {n: file_hash(dose_path / n) for n in ("study.json", "collection.json", "collection-seal.json", "dose-report.json")},
            "evaluation_path": str(evaluated), "evaluation_manifest_sha256": file_hash(evaluated / "manifest.json"),
            "model_manifest_sha256": evaluation["model_manifest_sha256"]}
        baseline_path = Path(dose_plan["baseline_evidence"]["path"])
        baseline_warmup = dose_plan["baseline_evidence"].get("execution_baseline", dose_plan["baseline_evidence"]["candidate"])["warmup_seconds"]
    require(not dose_check or baseline_path is not None, "Dose screening requires the verified normal baseline")
    baseline_evidence = None
    if baseline_path is not None:
        require(not check and healthy_day is None and not capacity, "Stable faults require a separate matched package")
        reference = plan_path(baseline_path)
        require(verify(reference)["status"] == "completed" and read(reference / "design.json").get("capacity_check"),
            "The normal baseline needs a complete capacity screen")
        summary = capacity_check.summarize(read(reference / "collection.json")["sessions"])
        require(summary == read(reference / "capacity-report.json") and summary["status"] == "candidate_found",
            "No verified normal-capacity candidate is available")
        selected = capacity_check.choose_baseline(summary, baseline_warmup)
        if dose_evidence:
            spec = capacity_check.confirmation_specification(spec, selected, dose_evidence["selected_quota_us"], dose_evidence["seeds"])
        else:
            builder = capacity_check.dose_specification if dose_check else capacity_check.matched_specification
            spec = builder(spec, selected)
        baseline_evidence = {"path": str(reference), "candidate": summary["candidate"], "execution_baseline": selected, "sha256": {
            n: file_hash(reference / n) for n in ("study.json", "collection.json", "collection-seal.json", "capacity-report.json")}}
    elif capacity:
        require(not check and healthy_day is None, "Capacity mode requires a separate control package")
        spec = capacity_check.specification(spec)
    elif healthy_day is not None:
        require(healthy_day in healthy_quota.ROLES and not check, "Invalid healthy quota day")
        spec = healthy_quota.specification(spec, healthy_day)
    elif nominal_pilot:
        require(not check, "The normal CPU quota study requires matched control and treatment sessions")
        quotas = {"bank-account": 38000, "bank-transfer": 20000}
        spec["cases"] = [{**c, "nominal_quota_us": quotas[c["target"]]} for c in spec["cases"] if c["dose"] == "strong"]
        spec.update(counter_pilot=True, nominal_pilot=True, repetitions_per_case=2, max_minutes=100,
                    nominal_low_rate=6, nominal_control_p95_ms={"bank-account": 250, "bank-transfer": 600})
    elif observe_counters:
        require(not check, "The CPU counter pilot requires matched control and treatment sessions")
        spec["cases"] = [c for c in spec["cases"] if c["target"] == "bank-account" and c["dose"] == "strong"]
        spec.update(counter_pilot=True, repetitions_per_case=2, max_minutes=55)
    seed = int.from_bytes(os.urandom(4), "big")
    binding = model_binding()
    if dose_evidence:
        require(binding["manifest_sha256"] == dose_evidence["model_manifest_sha256"], "The pilot used another frozen model")
    if baseline_evidence:
        label = "account-dose-confirmation" if dose_evidence else "account-dose-check" if dose_check else "stable-account-faults"
    elif capacity:
        label = "account-capacity-check"
    elif healthy_day:
        label = f"healthy-quota-day-{healthy_day}"
    else:
        label = "cpu-nominal-pilot" if nominal_pilot else "cpu-counter-pilot" if observe_counters else "cpu-check" if check else "cpu-matched"
    name = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + f"-{label}-" + uuid.uuid4().hex[:8]
    path = STUDIES / name
    path.mkdir(parents=True)
    rows = design(spec, seed, check, check_target)
    require(rows, "No CPU check target selected")
    atomic_json(path / "design.json", spec)
    workloads = {}
    for row in rows:
        file = path / f"session-{row['ordinal']:03d}.json"
        atomic_json(file, config_for(spec, row, name, check))
        workloads[str(row["ordinal"])] = digest(build_plan(load_config(file)))
    source = source_snapshot(path / "sources.zip")
    check_binding = None if check or healthy_day or capacity or baseline_evidence else check_evidence(check_paths, spec, source)
    plan = {"schema": SCHEMA, "created_at_utc": utc(), "seed": seed, "check_only": check, "rows": rows,
        "workloads_sha256": workloads, "source": source, "runtime": legacy.runtime(), "model": binding,
        "live_check": check_binding, "check_target": check_target,
        "limits": {"min_free_bytes": spec["min_free_gib"] * legacy.GIB, "max_growth_bytes": spec["max_growth_gib"] * legacy.GIB}}
    if healthy_day:
        plan["healthy_evidence"] = healthy_evidence(healthy_day, calibration_path, source)
    if capacity:
        reference = STUDIES / capacity_check.REFERENCE
        require(verify(reference)["status"] == "completed", "The normal quota validation reference is incomplete")
        plan["capacity_evidence"] = {"path": str(reference), "sha256": {
            n: file_hash(reference / n) for n in ("study.json", "collection.json", "collection-seal.json")}}
    if baseline_evidence:
        plan["baseline_evidence"] = baseline_evidence
    if dose_evidence:
        plan["dose_evidence"] = dose_evidence
    atomic_json(path / "study.json", plan)
    atomic_json(path / "plan-seal.json", {file.name: file_hash(file) for file in path.iterdir()})
    verify_plan(path)
    return {"study": str(path), "sessions": len(rows), "check_only": check, "traffic_started": False}


def verify_plan(path):
    plan, spec = read(path / "study.json"), read(path / "design.json")
    require(plan["schema"] == spec["schema"] == SCHEMA and spec["partition"] == "development_only", "CPU plan schema differs")
    files = read(path / "plan-seal.json")
    require(set(files) == {"design.json", "study.json", "sources.zip", *[f"session-{r['ordinal']:03d}.json" for r in plan["rows"]]},
        "CPU plan inventory differs")
    require(all(file_hash(inputs.confined(path / name, path)) == h for name, h in files.items()), "CPU plan seal differs")
    require(plan["rows"] == design(spec, plan["seed"], plan["check_only"], plan.get("check_target")), "CPU design order differs")
    parent, _ = continuation_parent(path, plan, spec)
    inherited = plan["continuation"]["inherited_sessions"] if parent is not None else 0
    day = spec.get("healthy_quota_day")
    if spec.get("stable_faults"):
        proof = plan["baseline_evidence"]
        checked = plan_path(proof["path"])
        require(set(proof["sha256"]) == {"study.json", "collection.json", "collection-seal.json", "capacity-report.json"}
                and all(file_hash(checked / n) == h for n, h in proof["sha256"].items()), "Normal-capacity reference changed")
        report = read(checked / "capacity-report.json")
        selected = proof.get("execution_baseline", proof["candidate"])
        require(selected == capacity_check.choose_baseline(report, selected["warmup_seconds"]), "Execution baseline was not measured")
        require(report["candidate"] == proof["candidate"] and report["status"] == "candidate_found"
                and spec["warmup_seconds"] == selected["warmup_seconds"]
                and all(c["nominal_quota_us"] == selected["normal_quota_us"] for c in spec["cases"]),
                "Matched study differs from the registered normal baseline")
        if spec.get("dose_confirmation"):
            dose = plan["dose_evidence"]
            pilot = plan_path(dose["path"])
            require(set(dose["sha256"]) == {"study.json", "collection.json", "collection-seal.json", "dose-report.json"}
                    and all(file_hash(pilot / n) == h for n, h in dose["sha256"].items()), "Dose evidence changed")
            output = inputs.confined(dose["evaluation_path"], REPO / "models/runs")
            require(file_hash(output / "manifest.json") == dose["evaluation_manifest_sha256"]
                    and read(pilot / "dose-report.json")["selected_quota_us"] == dose["selected_quota_us"]
                    and dose["seeds"] == sorted({r["seed"] for r in read(pilot / "collection.json")["sessions"]})
                    and dose["model_manifest_sha256"] == plan["model"]["manifest_sha256"]
                    and all(c["quota_us"] == dose["selected_quota_us"] for c in spec["cases"])
                    and spec["repetitions_per_case"] == 4
                    and not {r["seed"] for r in plan["rows"]} & set(dose["seeds"]), "Dose confirmation design differs")
    elif spec.get("capacity_check"):
        proof = plan["capacity_evidence"]
        checked = plan_path(proof["path"])
        require(set(proof["sha256"]) == {"study.json", "collection.json", "collection-seal.json"}
                and all(file_hash(checked / n) == h for n, h in proof["sha256"].items()), "Capacity reference changed")
    elif day:
        evidence = plan["healthy_evidence"]
        require(set(evidence) == ({"nominal_pilot", "calibration"} if day == 2 else {"nominal_pilot"}),
            "Healthy quota evidence inventory differs")
        for proof in evidence.values():
            checked = plan_path(proof["path"])
            require(set(proof["sha256"]) == {"study.json", "collection.json", "collection-seal.json"}
                    and all(file_hash(checked / name) == value for name, value in proof["sha256"].items()),
                    "Healthy quota reference changed")
        if day == 2:
            require(not {r["seed"] for r in plan["rows"]} & set(evidence["calibration"]["seeds"]), "Day 2 overlaps calibration seeds")
    elif not plan["check_only"]:
        for proof in plan["live_check"]:
            checked = plan_path(proof["path"])
            require(file_hash(checked / "study.json") == proof["study_sha256"]
                and file_hash(checked / "collection-seal.json") == proof["collection_seal_sha256"]
                and file_hash(checked / "collection.json") == read(checked / "collection-seal.json")["collection_sha256"],
                "Live CPU check proof differs")
    workload_by_pair = {}
    for row in plan["rows"]:
        name = f"session-{row['ordinal']:03d}.json"
        config = load_config(path / name)
        workload = digest(build_plan(config))
        expected = load_config(parent / name) if row["ordinal"] <= inherited else config_for(spec, row, path.name, plan["check_only"])
        require(config == expected and workload == plan["workloads_sha256"][str(row["ordinal"])],
            "CPU capture configuration or request plan differs")
        require(workload_by_pair.setdefault(row["pair_id"], workload) == workload, "Matched request plan differs")
    return plan, spec


def audit(config, manifest, rows, observation, receipt, spec):
    fault = config["fault"]
    nominal = config.get("nominal_quota_us")
    window = config["comparison_window"]
    measure = manifest["measurement_start_unix_ns"]
    scheduled_start = measure + window["start_seconds"] * 1_000_000_000
    scheduled_end = scheduled_start + window["duration_seconds"] * 1_000_000_000
    tolerance = spec["timing_tolerance_seconds"] * 1_000_000_000
    errors = []
    status = Counter(str(r.get("http_status")) for r in rows)
    begin, end = None, None
    if observation.get("status") != "completed" or observation.get("target") != config["cpu_target"]:
        errors.append("cpu_observation_incomplete")
    else:
        expected_quota = fault["quota_us"] if fault else nominal
        for phase, quota in (("before", nominal), ("active", expected_quota), ("late", expected_quota)):
            observed = observation[phase]
            if observed["quota"] != quota or observed["period"] != 100_000:
                errors.append("effective_cpu_limit_differs")
        if fault:
            begin = observation["apply_started_unix_ns"]
            end = observation.get("restored", {}).get("observed_unix_ns", 0)
            active = observation["active"]["observed_unix_ns"]
            release = observation["release_started_unix_ns"]
            if not (observation["before"]["observed_unix_ns"] <= begin
                    and scheduled_start <= begin <= active <= scheduled_start + tolerance
                    and active < observation["late"]["observed_unix_ns"] <= release
                    and scheduled_end <= release <= end <= scheduled_end + tolerance
                    and observation["restored"]["quota"] == nominal):
                errors.append("cpu_timing_or_restoration_out_of_bounds")
            if (receipt.get("leaseId") != manifest["fault_lease_id"] or receipt.get("service") != fault["target"]
                    or receipt.get("kind") != "cpu_quota" or any(receipt.get(k) != v for k, v in observation.items())):
                errors.append("cpu_receipt_identity_differs")
            delta = {k: observation["late"]["stats"][k] - observation["active"]["stats"][k]
                for k in ("nr_periods", "nr_throttled", "throttled_usec", "usage_usec")}
            if (receipt.get("throttling_delta") != delta or receipt.get("hitCount") != delta["nr_throttled"]
                    or delta["nr_throttled"] < spec["minimum_throttled_periods"]
                    or delta["throttled_usec"] < spec["minimum_throttled_usec"]
                    or delta["nr_periods"] < delta["nr_throttled"] or delta["usage_usec"] < 0):
                errors.append("cpu_throttling_not_confirmed")
        if nominal is not None:
            points = [observation.get(key, {}) for key in ("unlimited_before", "nominal_applied", "nominal_at_finish", "unlimited_after")]
            quotas = (None, nominal, nominal, None)
            times = [p.get("observed_unix_ns", 0) for p in points]
            ready_by = measure - (config["warmup_seconds"] - config["warmup_lead_in_seconds"]) * 1_000_000_000
            finish_by = measure + config["duration_seconds"] * 1_000_000_000
            if (any(p.get("quota") != q or p.get("period") != 100_000 or p.get("nano_cpus") != 0 for p, q in zip(points, quotas))
                    or not (0 < times[0] <= times[1] <= ready_by < finish_by <= times[2] <= times[3] <= finish_by + 12_000_000_000)):
                errors.append("normal_cpu_quota_lifecycle_differs")
    planned = {r["seq"]: r for r in build_plan(config)}
    seen, invalid = set(), []
    for row in rows:
        seq = row.get("seq")
        original = planned.get(seq)
        start, finish = row.get("started_unix_ns"), row.get("finished_unix_ns")
        valid = original is not None and seq not in seen and all(row.get(k) == v for k, v in original.items())
        valid = valid and row.get("outcome") == "http" and type(start) is int and type(finish) is int and start <= finish
        valid = valid and row.get("scheduled_unix_ns") == measure + row["offset_ns"]
        if valid and row["http_status"] != 200:
            valid = (fault is not None and begin is not None and end is not None and
                row["http_status"] in {500, 502, 503, 504} and finish > begin and start < end + spec["http_recovery_grace_seconds"] * 1_000_000_000)
        if not valid:
            invalid.append(seq)
        seen.add(seq)
    if invalid or seen != set(planned) or len(rows) != len(planned):
        errors.append("unexpected_request_or_response")
    result = {"errors": errors, "invalid_sequences": invalid, "all_http_status_counts": dict(status),
        "planned_requests": len(planned), "observed_requests": len(rows), "throttling_delta": receipt.get("throttling_delta")}
    if nominal is not None and not fault:
        latencies = [(r["finished_unix_ns"] - r["started_unix_ns"]) / 1e6 for r in rows
                     if r.get("seq") not in invalid and 0 <= r["offset_ns"] < config["duration_seconds"] * 1_000_000_000]
        p95 = percentile(latencies, .95)
        limit = spec["nominal_control_p95_ms"][config["cpu_target"]]
        latency_passed = p95 is not None and p95 <= limit
        if not latency_passed and not standalone_controls(spec):
            errors.append("normal_quota_control_latency_out_of_bounds")
        result["control_latency"] = {"p95_ms": p95, "limit_ms": limit}
        if standalone_controls(spec):
            result["control_latency"]["within_review_limit"] = latency_passed
    if spec.get("capacity_check"):
        result["control_latency"] = capacity_check.latency_review(rows, percentile)
    if spec.get("stable_faults") or spec.get("constant_nominal_rate"):
        review = capacity_check.baseline_review(rows, percentile)
        if spec.get("stable_faults") and not review["passed"]:
            errors.append("stable_account_baseline_latency_failed")
        result["baseline_latency"] = review
    result["passed"] = not errors
    return result


def save(path, state):
    atomic_json(path / "collection.json", state)
    atomic_json(path / "collection-seal.json", {"collection_sha256": file_hash(path / "collection.json")})


def status(path):
    path = plan_path(path)
    plan, state = read(path / "study.json"), {}
    if (path / "collection.json").exists():
        state = read(path / "collection.json")
    return {"study": str(path), "status": state.get("status", "planned"), "planned": len(plan["rows"]),
        "accepted": sum(r["passed"] for r in state.get("sessions", [])),
        "attempted": len(state.get("sessions", [])),
        "quarantined": sum(r.get("disposition") == "quarantined_http_5xx" for r in state.get("sessions", [])),
        "active_run": state.get("active_run"),
        "pause_reason": state.get("pause_reason"), "error": state.get("error"), "check_only": plan["check_only"]}


def cpu_files(run):
    directory = run / "labels"
    observation, receipt = (directory / name for name in ("cpu-observation.json", "fault-receipt.json"))
    return read(observation) if observation.exists() else {}, read(receipt) if receipt.exists() else {}


def verify(path):
    path = plan_path(path)
    plan, spec = verify_plan(path)
    state = read(path / "collection.json")
    require(file_hash(path / "collection.json") == read(path / "collection-seal.json")["collection_sha256"]
        and state["plan_sha256"] == file_hash(path / "study.json"), "CPU collection seal differs")
    require(state["status"] in {"completed", "paused", "failed", "interrupted"} and len(state["sessions"]) <= len(plan["rows"]), "CPU collection still active or invalid")
    _, parent = continuation_parent(path, plan, spec)
    if parent is not None:
        count = plan["continuation"]["inherited_sessions"]
        require(state["sessions"][:count] == parent["sessions"][:count], "Preserved CPU records differ from the original")
    seen = {tuple(p) for p in plan["model"]["training_processes"]}
    previous_end = 0
    for row, expected in zip(state["sessions"], plan["rows"]):
        require(all(row[k] == v for k, v in expected.items()), "CPU collection order differs")
        run = inputs.confined(row["run_path"], RUNS)
        require(file_hash(run / "seal.json") == row["seal_sha256"], "CPU capture seal binding differs")
        doc, checked = read(run / "manifest.json"), validate(run)
        config = load_config(path / f"session-{row['ordinal']:03d}.json")
        require(doc["config"] == config and doc["source"]["fingerprint"] == capture_source(plan, row["ordinal"]), "CPU capture source/config differs")
        require(doc["capture_start_unix_ns"] >= previous_end and all(doc["capture_end_unix_ns"] <= a or doc["capture_start_unix_ns"] >= b
            for a, b in plan["model"]["training_capture_intervals"]), "CPU capture intervals overlap")
        if spec.get("healthy_quota_day") == 2:
            require(healthy_quota.local_date(doc["capture_start_unix_ns"]).isoformat() >
                    plan["healthy_evidence"]["calibration"]["last_capture_date_istanbul"], "Day 2 capture overlaps the calibration date")
        previous_end = doc["capture_end_unix_ns"]
        keys = {(service, doc["stack_before"][service]["started_at"]) for service in SERVICES}
        require(not seen & keys, "CPU capture reused an application process")
        seen |= keys
        observation, receipt = cpu_files(run)
        measured = capture_audit(run, config, doc, observation, receipt, spec)
        require(measured == row["audit"], "CPU audit differs")
        legacy.check_images(doc["stack_before"], plan["model"]["images"])
        passed = checked["status"] == "completed" and checked["quality_passed"] and measured["passed"] and row["stack_after"] == doc["stack_before"] and row["db_after"] == EXPECTED_DB
        require(row["passed"] == passed, "CPU technical acceptance differs")
        if row.get("disposition"):
            require(row["disposition"] == "quarantined_http_5xx" and response_only_quarantine(row, spec, doc, checked),
                "Quarantined capture is not a complete response-only failure")
    if state["status"] in {"completed", "paused"}:
        require(not state.get("active_run") and all(r["passed"] or
                (standalone_controls(spec) and r.get("disposition") == "quarantined_http_5xx")
                for r in state["sessions"]), "CPU package has an unfinished capture")
        require(plan["check_only"] or standalone_controls(spec) or len(state["sessions"]) % 2 == 0,
            "CPU package has an incomplete pair")
    if state["status"] == "completed":
        require(len(state["sessions"]) == len(plan["rows"]), "CPU package is incomplete")
    return status(path)


def capture_audit(run, config, doc, observation, receipt, spec):
    result = audit(config, doc, read_jsonl(run / "requests.jsonl"), observation, receipt, spec)
    if spec.get("counter_pilot"):
        observer = counter_pilot.audit(run, doc)
        if standalone_controls(spec) and any(n * 100 < 95 * observer["windows_per_service"]
                                                for n in observer["usable_windows"].values()):
            observer["errors"].append("healthy_quota_counter_coverage_below_95_percent")
            observer["passed"] = False
        result["counter_observer"] = observer
        result["errors"].extend(observer["errors"])
        result["passed"] = result["passed"] and observer["passed"]
    return result


def response_only_quarantine(row, spec, doc, checked):
    complete = checked["status"] == "completed" and checked["quality_passed"]
    response_failure = (checked["status"] == "failed" and not checked["quality_passed"]
                        and checked.get("errors") == ["healthy_session_contains_failed_requests"])
    if (not standalone_controls(spec) or row["passed"] or doc["config"].get("fault") is not None
            or not (complete or response_failure)
            or row["audit"]["errors"] != ["unexpected_request_or_response"]
            or row["stack_after"] != doc["stack_before"] or row["db_after"] != EXPECTED_DB):
        return False
    run = Path(row["run_path"])
    requests = read_jsonl(run / "requests.jsonl")
    failures = [r for r in requests if r.get("http_status") != 200]
    if not failures or any(r.get("outcome") != "http" or r.get("http_status") not in {500, 502, 503, 504} for r in failures):
        return False
    observation, receipt = cpu_files(run)
    response_neutral = [{**r, "http_status": 200} for r in requests]
    return audit(doc["config"], doc, response_neutral, observation, receipt, spec)["passed"]


def collect(path, plan, spec, state, row):
    ordinal = row["ordinal"]
    require(not LOCK.exists() and database_state() == EXPECTED_DB, "Local fixture/experiment is not clean")
    retained = isolate_spool(path, ordinal)
    previous = stack_snapshot()
    command(*COMPOSE, "restart", *sorted(SERVICES))
    ensure_ready()
    before = stack_snapshot()
    legacy.check_images(before, plan["model"]["images"])
    require(all(before[s]["started_at"] != previous[s]["started_at"] for s in SERVICES), "Applications did not restart")
    runner_type = counter_pilot.CounterRunner if spec.get("counter_pilot") else CpuRunner
    runner = runner_type(path / f"session-{ordinal:03d}.json")
    state["active_run"] = str(runner.run)
    save(path, state)
    print(json.dumps({"starting": ordinal, "total": len(plan["rows"]), "pair": row["pair_id"], "condition": row["condition"]}), flush=True)
    capture, _ = runner.run_session()
    doc, checked = read(capture / "manifest.json"), validate(capture)
    observation, receipt = cpu_files(capture)
    measured = capture_audit(capture, doc["config"], doc, observation, receipt, spec)
    if not unresolved(capture):
        kernel_baseline(row["case"]["target"])
    after, db = stack_snapshot(), database_state()
    passed = (checked["status"] == "completed" and checked["quality_passed"] and measured["passed"]
        and before == after == doc["stack_before"] and db == EXPECTED_DB and doc["source"]["fingerprint"] == plan["source"]["fingerprint"])
    record = {**row, "run_path": str(capture), "seal_sha256": file_hash(capture / "seal.json"),
        "passed": passed, "audit": measured, "stack_after": after, "db_after": db, "retained_archive": retained}
    if not passed:
        invalid = set(measured["invalid_sequences"])
        record["failure_diagnostic"] = {
            "engine_errors": checked["errors"], "audit_errors": measured["errors"],
            "baseline_latency": measured.get("baseline_latency"),
            "requests": [{"seq": r["seq"], "action": r["action"], "http_status": r.get("http_status"),
                          "phase": "warmup" if r["offset_ns"] < 0 else "measurement",
                          "offset_seconds": r["offset_ns"] / 1e9}
                         for r in read_jsonl(capture / "requests.jsonl") if r["seq"] in invalid][:10]}
    quarantine = (before == after == doc["stack_before"] and doc["source"]["fingerprint"] == plan["source"]["fingerprint"]
                  and response_only_quarantine(record, spec, doc, checked))
    if quarantine:
        record["disposition"] = "quarantined_http_5xx"
    state["sessions"].append(record)
    if not unresolved(capture):
        state.pop("active_run")
    save(path, state)
    print(json.dumps({"finished": ordinal, "passed": passed, "engine_errors": checked["errors"], "audit_errors": measured["errors"],
        "http": measured["all_http_status_counts"], "throttling": measured["throttling_delta"],
        "disposition": record.get("disposition"), "failure_diagnostic": record.get("failure_diagnostic")}), flush=True)
    require((passed or quarantine) and not state.get("active_run"),
        f"CPU technical check failed at session {ordinal} ({row['condition']}); "
        f"details={json.dumps(record.get('failure_diagnostic'), ensure_ascii=False)}; "
        "attempts preserved and no automatic retry")


def unresolved(run):
    if not run:
        return False
    directory = Path(run) / "labels"
    journal = directory / "cpu-journal.json"
    worker = directory / "cpu-worker-owner.json"
    return ((journal.exists() and not read(journal)["restored"])
        or (worker.exists() and process_alive(read(worker)["pid"])))


def check_clock():
    wall, monotonic = time.time_ns(), time.perf_counter_ns()
    maximum_step = 0
    for _ in range(6):
        time.sleep(1)
        maximum_step = max(maximum_step, abs((time.time_ns() - wall) - (time.perf_counter_ns() - monotonic)))
    before = time.time_ns()
    docker_now = int(command(*COMPOSE, "exec", "-T", "bank-account", "date", "+%s%N"))
    after = time.time_ns()
    tolerance = 250_000_000
    return {"checked_at_utc": utc(), "max_wall_monotonic_drift_ns": maximum_step, "docker_wall_ns": docker_now,
        "host_read_bounds_ns": [before, after],
        "passed": maximum_step <= 100_000_000 and before - tolerance <= docker_now <= after + tolerance}


def run(path, max_minutes=None):
    path = plan_path(path)
    plan, spec = verify_plan(path)
    require(not LOCK.exists() and not BATCH_LOCK.exists(), "An experiment owns the stack")
    minutes = spec["max_minutes"] if max_minutes is None else max_minutes
    require(20 <= minutes <= 300, "Time budget must be 20..300 minutes")
    if (path / "collection.json").exists():
        require(verify(path)["status"] == "paused", "Only a clean paused CPU package can resume")
        state = read(path / "collection.json")
    else:
        state = {"status": "planned", "sessions": [], "plan_sha256": file_hash(path / "study.json"), "invocations": []}
    owner = {"kind": "cpu-quota-study", "pid": os.getpid(), "study_path": str(path), "started_at_utc": utc()}
    BATCH_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with BATCH_LOCK.open("x", encoding="utf-8") as file:
        json.dump(owner, file)
        file.flush()
        os.fsync(file.fileno())
    start = time.monotonic()
    single = plan["check_only"] or standalone_controls(spec)
    try:
        require(not LOCK.exists(), "A capture acquired the stack concurrently")
        state.update(status="running", pause_reason=None)
        state["invocations"].append({"started_at_utc": utc(), "max_minutes": minutes})
        (path / "stop-request.json").unlink(missing_ok=True)
        save(path, state)
        require(model_binding() == plan["model"] and legacy.runtime() == plan["runtime"], "Registered model or environment differs")
        snapshot = path / "runtime-source-check.zip"
        require(source_snapshot(snapshot)["fingerprint"] == plan["source"]["fingerprint"], "Collection source changed since registration")
        snapshot.unlink()
        require(os.name == "nt" and os.environ.get("DOCKER_HOST", DOCKER_CONTEXT) == DOCKER_CONTEXT and
            command("docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}") == DOCKER_CONTEXT and
            command("docker", "info", "--format", "{{.OSType}} {{.CgroupVersion}}") == "linux 2", "Local Docker Desktop Linux/cgroup-v2 engine required")
        ensure_ready()
        legacy.check_images(stack_snapshot(), plan["model"]["images"])
        require(database_state() == EXPECTED_DB, "Database is not at the clean baseline")
        for control in CONTROL.glob("*-fault.json"):
            value = read(control)
            require(not value.get("fail") and value.get("delayMs", 0) == 0, "An application fault control is active")
        for case in sorted({r["case"]["target"] for r in plan["rows"]}):
            kernel_baseline(case)
        if spec.get("counter_pilot"):
            command(sys.executable, "-B", "-m", "experiments.cpu_counter_pilot", "--probe")
        if spec.get("healthy_quota_day") == 2:
            require(healthy_quota.local_date().isoformat() > plan["healthy_evidence"]["calibration"]["last_capture_date_istanbul"],
                "Day 2 must start on a later Istanbul calendar date than Day 1")
        state.setdefault("storage_baseline", legacy.storage_snapshot(path))
        for row in plan["rows"][len(state["sessions"]):]:
            boundary = single or len(state["sessions"]) % 2 == 0
            disk = legacy.budget_reason(plan, state, legacy.storage_snapshot(path), 1 if single or not boundary else 2)
            require(not disk or boundary, "Storage budget fell inside a pair; preserved partial record")
            if boundary:
                remaining = minutes * 60 - (time.monotonic() - start)
                why = disk or ("operator_stop" if (path / "stop-request.json").exists() else None)
                reserve = 420 if plan["check_only"] else 540 if single else 1020
                why = why or ("time_budget" if remaining < reserve else None)
                if why:
                    state.update(status="paused", pause_reason=why)
                    break
                if plan.get("continuation") or spec.get("counter_pilot"):
                    clock = check_clock()
                    state.setdefault("clock_checks", []).append(clock)
                    save(path, state)
                    if not clock["passed"]:
                        state.update(status="paused", pause_reason="clock_unstable")
                        break
                if spec.get("observe_host"):
                    observation = {"before_ordinal": row["ordinal"], **host_observation.observe()}
                    state.setdefault("host_resource_checks", []).append(observation)
                    save(path, state)
                    print(json.dumps({"host_resources": observation}), flush=True)
            collect(path, plan, spec, state, row)
        else:
            state["status"] = "completed"
    except BaseException as error:
        state.update(status="interrupted" if isinstance(error, KeyboardInterrupt) else "failed", error=str(error) or type(error).__name__)
        raise
    finally:
        state["stopped_at_utc"] = utc()
        save(path, state)
        if not LOCK.exists() and not unresolved(state.get("active_run")):
            require(read(BATCH_LOCK) == owner, "CPU package ownership changed")
            BATCH_LOCK.unlink()
    return status(path)


def stop(path):
    path = plan_path(path)
    require(status(path)["status"] == "running", "No active CPU package")
    atomic_json(path / "stop-request.json", {"requested_at_utc": utc()})
    single = standalone_controls(read(path / "design.json"))
    return {"stop_requested": True, "boundary": "finish current session" if single else "finish current pair"}


def recover(path):
    path = plan_path(path)
    owner = read(BATCH_LOCK)
    require(owner["kind"] == "cpu-quota-study" and Path(owner["study_path"]).resolve() == path and
        not process_alive(owner["pid"]), "CPU package recovery requires a dead matching owner")
    state = read(path / "collection.json")
    active = state.get("active_run")
    if active:
        capture = inputs.confined(active, RUNS)
        directory = capture / "labels"
        worker = directory / "cpu-worker-owner.json"
        require(not worker.exists() or not process_alive(read(worker)["pid"]), "CPU worker is still restoring the quota")
        observer = capture / counter_pilot.OWNER
        require(not observer.exists() or not process_alive(read(observer)["pid"]), "CPU counter observer is still finishing")
        command(*COMPOSE, "start")
        journal_path = directory / "cpu-journal.json"
        if journal_path.exists():
            journal = read(journal_path)
            if not journal["restored"]:
                result = restore(journal)
                atomic_json(path / "recovery-quota.json", {**journal, "restored": True, "restored_observation": result})
        if LOCK.exists():
            lock = read(LOCK)
            require(lock["pid"] == owner["pid"] and Path(lock["run_path"]).resolve() == capture, "CPU capture lock owner differs")
            recover_run(capture)
    require(not LOCK.exists(), "CPU capture lock was not recovered")
    command(*COMPOSE, "start", "otel-collector")
    state.update(status="interrupted", error="Recovered interrupted CPU package; preserve partial evidence")
    save(path, state)
    require(read(BATCH_LOCK) == owner, "CPU recovery owner changed")
    BATCH_LOCK.unlink()
    return status(path)


def prepare(path):
    from experiments.campaign_processing import _process_admitted
    path = plan_path(path)
    checked = verify(path)
    require(checked["status"] == "completed" and not checked["check_only"], "Only a complete CPU data package is eligible for processing")
    plan, state = read(path / "study.json"), read(path / "collection.json")
    rows = []
    for item in state["sessions"]:
        if not item["passed"]:
            continue
        doc = read(Path(item["run_path"]) / "manifest.json")
        scenario = item["case"]["target"] + "-cpu-" + item["case"]["dose"]
        rows.append({**item, "run_id": doc["run_id"], "config": doc["config"],
            "measurement_start_unix_ns": doc["measurement_start_unix_ns"], "scenario": scenario if item["condition"] == "treatment" else "healthy",
            "role": "development_only", "paired_scenario": scenario, "traffic_pattern": doc["config"]["workload_family"]})
    healthy = "healthy_evidence" in plan or "capacity_evidence" in plan
    duplicates = [] if healthy else [{"sha256": plan["workloads_sha256"][str(a["ordinal"])], "sessions": [a["run_id"], b["run_id"]],
        "intentional_matched_pair": True} for a, b in zip(rows[::2], rows[1::2])]
    entry = {"kind": "healthy-cpu-quota-development" if healthy else "matched-cpu-quota-development",
        "path": str(path), "study_sha256": file_hash(path / "study.json"),
        "collection_sha256": file_hash(path / "collection.json"), "model_sha256": plan["model"]["manifest_sha256"]}
    if "baseline_evidence" in plan:
        entry["baseline_evidence"] = plan["baseline_evidence"]
    if "dose_evidence" in plan:
        entry["dose_evidence"] = plan["dose_evidence"]
    if healthy:
        require(len(set(plan["workloads_sha256"].values())) == len(plan["rows"]), "Healthy workloads must be unique")
        require(rows, "No accepted healthy captures are available for processing")
        evidence_key = "healthy_evidence" if "healthy_evidence" in plan else "capacity_evidence"
        entry[evidence_key] = plan[evidence_key]
        entry["quarantined_sessions"] = [r for r in state["sessions"] if not r["passed"]]
    if plan.get("continuation"):
        entry["continuation"] = plan["continuation"]
    output = OUTPUTS / path.name
    _process_admitted([entry], rows, duplicates, output)
    require(read(output / "processing.json")["source"]["fingerprint"] == plan["source"]["fingerprint"], "Processing source differs")
    return {"prepared": str(output), "captures": len(rows)}
