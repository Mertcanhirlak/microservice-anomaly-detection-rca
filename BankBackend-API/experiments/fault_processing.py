"""Admit complete fault collections and evaluate existing frozen models only."""
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from experiments.fault_plan import file_hash, frozen_context, read, require
from experiments.fault_study import BATCH_LOCK, verify_collection
from experiments.protocol import LOCK, REPO, atomic_json

COUNT_NAMES = ("total_windows", "decided_windows", "abstained_windows", "positive_windows", "negative_windows",
    "true_positive", "false_positive", "true_negative", "false_negative", "abstained_positive", "abstained_negative", "excluded_recovery_or_unknown")


def aggregate(rows):
    counts = Counter({name: 0 for name in COUNT_NAMES})
    detected = missed = undecided = 0
    for row in rows:
        counts.update({name: row["system"][name] for name in COUNT_NAMES})
        if row["system"]["true_positive"]:
            detected += 1
        elif row["system"]["abstained_positive"]:
            undecided += 1
        else:
            missed += 1
    positive_decisions = counts["true_positive"]+counts["false_negative"]
    negative_decisions = counts["false_positive"]+counts["true_negative"]
    return {**dict(counts), "sessions": len(rows), "sessions_with_injection_alarm": detected,
        "sessions_without_alarm_all_positive_decisions_available": missed,
        "sessions_without_alarm_some_positive_decisions_unavailable": undecided,
        "sessions_with_pre_injection_alarm": sum(any(w["alarm"] is True and w["phase"] == "pre_injection" for w in row["system_windows"]) for row in rows),
        "positive_alarm_fraction_including_abstentions": counts["true_positive"]/counts["positive_windows"] if counts["positive_windows"] else None,
        "positive_decision_coverage": positive_decisions/counts["positive_windows"] if counts["positive_windows"] else None,
        "recall_among_decided_positive": counts["true_positive"]/positive_decisions if positive_decisions else None,
        "false_alarm_fraction_among_decided_negative": counts["false_positive"]/negative_decisions if negative_decisions else None,
        "negative_decision_coverage": negative_decisions/counts["negative_windows"] if counts["negative_windows"] else None}


def summarize_faults(evaluation, session_info):
    methods = defaultdict(list)
    for item in evaluation["sessions"]:
        methods[item["method"]].append(item)
    result = {}
    for method, rows in methods.items():
        require(len(rows) == 6 and {row["session_id"] for row in rows} == set(session_info), "Expected every test session once per method")
        by_scenario, by_rate = defaultdict(list), defaultdict(list)
        details = []
        for row in rows:
            info = session_info[row["session_id"]]
            by_scenario[info["scenario"]].append(row)
            by_rate[str(info["rps"])].append(row)
            details.append({"session_id": row["session_id"], "scenario": info["scenario"], "rps": info["rps"],
                "system": row["system"], "service_window_coverage": row["service_window_coverage"],
                "pre_injection_alarm_present": any(w["alarm"] is True and w["phase"] == "pre_injection" for w in row["system_windows"]),
                "first_alarm_delay_seconds_from_injection": row["first_alarm_delay_seconds_from_injection"],
                "first_score_opportunity_seconds_from_injection": row["first_score_opportunity_seconds_from_injection"]})
        result[method] = {"overall": aggregate(rows), "by_scenario": {key: aggregate(value) for key, value in by_scenario.items()},
            "by_rps": {key: aggregate(value) for key, value in by_rate.items()}, "per_session": details,
            "per_service": {service: dict(Counter({name: sum(row["per_service"][service][name] for row in rows) for name in COUNT_NAMES})) for service in rows[0]["per_service"]}}
    require(set(result) == {"robust_deviation", "isolation_forest"}, "Both frozen methods are required")
    return result


def process_study(study, preregistration_proof, prepared, features, evaluation, report):
    require(not LOCK.exists() and not BATCH_LOCK.exists(), "Active/interrupted measurement owns the environment")
    study, prepared, features, evaluation, report = map(lambda p: Path(p).resolve(), (study, prepared, features, evaluation, report))
    sources, attempt = report.with_suffix(".sources.zip"), report.with_suffix(".attempt.json")
    outputs = [prepared, features, evaluation, report, sources, attempt]
    require(len(set(outputs)) == len(outputs) and not any(path.exists() for path in outputs), "All processing outputs must be new")
    require(not any(a.is_relative_to(b) for a in outputs for b in outputs if a != b), "Processing output paths must not overlap")
    checked = verify_collection(study, preregistration_proof)
    plan = read(study / "study.json")
    bundle = Path(plan["frozen_model"]["binding"]["bundle_path"])
    # Heavy imports and all data/model access occur after full collection admission.
    from ml_data.features import build_features, verify_features
    from ml_data.prepare import build, verify_prepared
    from ml_models.evaluation import evaluate_study, verify_evaluation
    from ml_models.study import utc
    progress = {"status": "running", "started_at_utc": utc(), "collection": checked}
    atomic_json(attempt, progress)
    try:
        dataset = build(prepared, REPO.parent / "research", selected_bank=[Path(path) for path in checked["runs"]], include_rcaeval=False)
        require(len(dataset["sessions"]) == 6 and all(row["source"] == "bank" and row["role"] == "test" for row in dataset["sessions"]), "Only the six preregistered Bank test sessions are allowed")
        build_features(prepared, features)
        evaluated = evaluate_study(bundle, evaluation, features)
        collection = read(study / "collection.json")
        session_info = {"bank:"+read(Path(row["run_path"]) / "manifest.json")["run_id"]: row for row in collection["sessions"]}
        summaries = summarize_faults(read(evaluation / "evaluation.json"), session_info)
        unchanged = frozen_context(bundle) == plan["frozen_model"]
        proof = {"recorded_at_utc": utc(), "collection": checked, "prepared": verify_prepared(prepared),
            "features": verify_features(features), "evaluation": verify_evaluation(evaluation), "admission": evaluated["admission"],
            "frozen_model_unchanged": unchanged, "model_refitted": False, "thresholds_changed": False,
            "measured_requests": sum(read(study / f"fault-quality-{row['ordinal']:02d}.json")["measured_requests"] for row in collection["sessions"]),
            "generator_drops": sum(read(study / f"fault-quality-{row['ordinal']:02d}.json")["generator_drops"] for row in collection["sessions"]),
            "database_after_cleanup": collection["database_after_cleanup"], "summaries": summaries,
            "fault_evidence": [{"ordinal": row["ordinal"], "scenario": row["scenario"], "rps": row["rps"],
                "http_and_receipt": read(study / f"fault-quality-{row['ordinal']:02d}.json"),
                "base_quality": read(Path(row["run_path"]) / "quality.json")} for row in collection["sessions"]],
            "research_sufficiency_claimed": False, "ranking_evaluated": False,
            "interpretation": "Injection-overlap detection, healthy-prefix false alarms and recovery-unknown observations; no impact-ground-truth or root-cause accuracy claim"}
        proof["passed"] = all((unchanged, proof["measured_requests"] == 7200, proof["generator_drops"] == 0,
            proof["evaluation"]["prediction_rows"] == 1440, proof["admission"]["test_sessions"] == 6,
            proof["admission"]["test_lifecycle_groups"] == 6,
            all(row["overall"]["total_windows"] == 144 and row["overall"]["positive_windows"] == 36 and row["overall"]["negative_windows"] == 36 and row["overall"]["excluded_recovery_or_unknown"] == 72 for row in summaries.values())))
        # No acceptance gate depends on alarm counts, recall or coverage.
        with zipfile.ZipFile(sources, "w", zipfile.ZIP_DEFLATED) as archive:
            for name in ("experiments/fault_quality.py", "experiments/fault_study.py", "experiments/fault_processing.py",
                         "scripts/fault_study.py", "scripts/process_fault_study.py", "ml_models/evaluation.py", "ml_models/heldout.py"):
                archive.write(REPO / name, name)
        proof["processing_sources"] = {"path": str(sources), "sha256": file_hash(sources)}
        require(file_hash(study / "collection.json") == checked["collection_sha256"], "Collection changed during processing")
        atomic_json(report, proof)
        progress.update(status="completed" if proof["passed"] else "failed", report_path=str(report), report_sha256=file_hash(report))
    except BaseException as error:
        progress.update(status="failed", error=str(error))
        raise
    finally:
        progress["finished_at_utc"] = utc()
        atomic_json(attempt, progress)
    return proof
