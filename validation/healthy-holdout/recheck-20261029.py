"""Read-only interruption audit; never recollect, refit or overwrite prior evidence."""
import hashlib
import json
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

root = Path(__file__).resolve().parents[2]
repo = root / "BankBackend-API"
sys.path.insert(0, str(repo))
from experiments.engine import validate
from experiments.healthy_holdout import binding
from experiments.healthy_repeats import config_for
from experiments.protocol import CONTROL, LOCK, SERVICES, atomic_json, build_plan, digest
from ml_data.features import verify_features
from ml_data.prepare import sha256, verify_prepared
from ml_data.repeat_context import audit_contexts
from ml_models.evaluation import verify_evaluation
from ml_models.heldout import admit_separate_test
from ml_models.study import verify_study


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


output = Path(__file__).with_name("recheck-20261029-v1.json")
require(not output.exists(), "Preserve the existing recheck; choose a new output version")
study = repo / "experiments/studies/20261029T085741Z-healthy-holdout"
bundle = repo / "models/runs/20261029-bank-repeats-v1"
evaluation = repo / "models/runs/20261029-healthy-holdout-v1"
prepared = repo / "datasets/prepared/20261029-holdout-v1"
features = repo / "datasets/features/20261029-holdout-v1"
acceptance_path = output.with_name("acceptance-20261029-v1.json")
diagnostic_path = output.with_name("diagnostic-20261029-v1.json")
paths = [study / "study.json", acceptance_path, diagnostic_path,
         root / "plan1.0.md", root / "kor_test_asama8_2026-10-29.md"]
paths += [directory / "manifest.json" for directory in (bundle, evaluation, prepared, features)]
original = {str(path): sha256(path) for path in paths}
s, a, frozen, fm = read(paths[0]), read(acceptance_path), read(bundle / "manifest.json"), read(features / "manifest.json")
require(not LOCK.exists(), "An experiment still owns the environment")
require(s["status"] == "completed" and len(s["sessions"]) == 6, "Incomplete held-out collection")
require(a["passed"] and a["study_sha256"] == sha256(paths[0]), "Acceptance is incomplete or stale")
require(binding(bundle) == s["frozen_model"], "Frozen model binding changed")
require(sha256(Path(s["reference_study"]) / "study.json") == s["reference_study_sha256"], "Reference changed")
require(digest(s["design"]) == s["design_sha256"], "Design changed")

with zipfile.ZipFile(study / "study-sources.zip") as archive:
    require(archive.testzip() is None, "Study source ZIP is damaged")
    require(set(archive.namelist()) == set(s["source"]["files_sha256"]), "Source ZIP inventory differs")
    for name, checksum in s["source"]["files_sha256"].items():
        require(hashlib.sha256(archive.read(name)).hexdigest() == checksum, "Archived source changed: " + name)
        require(sha256(repo / name) == checksum, "Measured source differs from current source: " + name)

runs, contexts = [], []
for expected, item in zip(s["design"], s["sessions"]):
    require(all(item[key] == value for key, value in expected.items()), "Session design differs")
    run = Path(item["run_path"])
    result, document = validate(run), read(run / "manifest.json")
    require(result["integrity_passed"] and result["quality_passed"] and result["status"] == "completed", "Raw run failed")
    require(document["config"] == read(item["config_path"]) == config_for(expected, study.name), "Config changed")
    require(item["plan_sha256"] == digest(build_plan(document["config"])), "Request plan changed")
    require(item["http_status_counts"] == {"200": item["sent_requests"]} and item["generator_drops"] == 0, "Request totals differ")
    require(item["source_matches_preregistration"] and item["application_lifecycle_unchanged_during_run"], "Source/lifecycle check failed")
    before = read(study / f"context-{expected['ordinal']:02d}-before.json")
    after = read(study / f"context-{expected['ordinal']:02d}-after.json")
    contexts.append((expected, before, after, document))
    runs.append({"run_path": str(run), **result})
    print(json.dumps({"checked_run": expected["ordinal"], **result}), flush=True)
require(runs == a["runs"], "Raw checks differ from recorded acceptance")
context = audit_contexts(contexts, SERVICES)
require(context == a["context_audit"], "Context audit differs")
prepared_check, feature_check = verify_prepared(prepared), verify_features(features)
model_check, evaluation_check = verify_study(bundle), verify_evaluation(evaluation)
require(prepared_check == a["prepared"] and feature_check == a["features"] and evaluation_check == a["evaluation"], "Derived outputs differ")
admission = admit_separate_test(bundle, frozen, Path(frozen["feature_path"]), features,
                               read(Path(frozen["feature_path"]) / "manifest.json"), fm)
require(admission == a["admission"], "Forward-test admission differs")
require(not a["model_refitted"] and not a["thresholds_changed"] and a["frozen_model_unchanged"], "Frozen policy violated")

predictions, summary = read(evaluation / "predictions.json"), read(evaluation / "evaluation.json")
require(summary["sessions"] == a["per_session"], "Saved evaluations disagree")
totals, seen = defaultdict(Counter), set()
for row in summary["sessions"]:
    method, session = row["method"], row["session_id"]
    selected = [p for p in predictions if p["method"] == method and p["session_id"] == session]
    require(len(selected) == 90, "Prediction coverage differs")
    for window in row["system_windows"]:
        matching = [p for p in selected if p["window_index"] == window["window_index"]]
        require(len(matching) == 5 and all(p["alarm"] is not None for p in matching), "Missing decision")
        require(all(p["alarm"] == (p["score"] > p["threshold"]) for p in matching), "Prediction rule differs")
        require(window["alarm"] == any(p["alarm"] for p in matching), "System alarm differs from predictions")
        require(window["phase"] == "healthy_control", "Non-healthy window entered this test")
        totals[method]["false_positive"] += int(window["alarm"])
        totals[method]["total_windows"] += 1
        for p in matching:
            identity = (method, session, p["service"], p["window_index"])
            require(identity not in seen, "Duplicate prediction")
            seen.add(identity)
    require(row["system"]["false_positive"] == sum(w["alarm"] for w in row["system_windows"]), "Session alarm total differs")
require(len(seen) == len(predictions) == 1080, "Missing or extra predictions")
for method, counts in totals.items():
    require(all(a["totals"][method][name] == value for name, value in counts.items()), "Acceptance alarm totals differ")
require(sum(x["sent_requests"] for x in s["sessions"]) == a["measured_requests"] == 5400, "Request total differs")
require(a["generator_drops"] == 0, "Generator drops recorded")
require(sha256(Path(a["processing_sources"]["path"])) == a["processing_sources"]["sha256"], "Processing ZIP checksum differs")
for path in (Path(a["processing_sources"]["path"]), bundle / "model-sources.zip", evaluation / "evaluation-sources.zip"):
    with zipfile.ZipFile(path) as archive:
        require(archive.testzip() is None, "Damaged source ZIP: " + str(path))
diagnostic = read(diagnostic_path)
require(diagnostic["model_manifest_sha256"] == sha256(bundle / "manifest.json"), "Diagnostic model binding differs")
require(diagnostic["test_feature_manifest_sha256"] == sha256(features / "manifest.json"), "Diagnostic feature binding differs")
require(diagnostic["alarm_count"] == totals["robust_deviation"]["false_positive"], "Diagnostic alarm count differs")
require(all(not read(path).get("fail") and read(path).get("delayMs", 0) == 0 for path in CONTROL.glob("*-fault.json")), "Fault control remains enabled")
temporary_files = [str(file) for path in (study, prepared, features, evaluation) for file in path.rglob("*.tmp")]
require(not temporary_files, "Unfinished output files exist")
require(original == {str(path): sha256(path) for path in paths}, "Audit modified existing evidence")
proof = {"recorded_at_utc": datetime.now(timezone.utc).isoformat(), "passed": True,
         "purpose": "Verify saved outputs after the conversation was interrupted by a usage limit",
         "study": str(study), "raw_runs": runs, "context": context, "prepared": prepared_check,
         "features": feature_check, "model": model_check, "evaluation": evaluation_check,
         "admission": admission, "recomputed_system_totals": {k: dict(v) for k, v in totals.items()},
         "measured_requests": 5400, "generator_drops": 0, "frozen_model_unchanged": True,
         "experiment_lock_present": False, "unfinished_output_files": temporary_files,
         "fault_controls_disabled": True, "original_evidence_unchanged": True,
         "collection_repeated": False, "model_refitted": False, "unit_tests_rerun": False,
         "database_state": "Historical cleanup evidence preserved; live database not queried by this offline audit",
         "input_sha256": original, "audit_source_sha256": sha256(Path(__file__))}
atomic_json(output, proof)
require(read(output) == proof, "Saved audit does not round-trip")
print(json.dumps({"passed": True, "report": str(output), "sessions": 6, "predictions": 1080,
                  "system_totals": proof["recomputed_system_totals"]}), flush=True)
