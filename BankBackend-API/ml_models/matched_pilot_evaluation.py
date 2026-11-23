"""Fixed r2 joint models on the new matched development pilot; no refitting."""
from collections import Counter
from pathlib import Path
import json
import zipfile

import joblib

from experiments import matched_pilot as pilot
from experiments.campaign_processing import verify_processed
from experiments.collection_campaign import file_hash, read, require
from experiments.protocol import REPO, atomic_json
from ml_models import two_day_inputs as shared
from ml_models import two_day_study as frozen
from ml_models.evaluation import summarize, counts, injection_phase
from ml_models.study import utc
from ml_models.v2_detectors import METHODS

SOURCES = ("experiments/matched_pilot.py", "experiments/designs/matched-r2-pilot-v1.json",
    "ml_models/matched_pilot_evaluation.py", "scripts/matched_pilot.py",
    "ml_models/evaluation.py", "ml_data/features.py", "ml_data/windowing.py", "ml_data/feature_policy.json")


def summarize_pilot(predictions, labels, services):
    require({shared.identity(r) for r in labels} == {shared.identity(r) for r in predictions}, "Pilot label inventory differs")
    require(len({(*shared.identity(r), r["method"]) for r in predictions}) == len(predictions), "Duplicate pilot predictions")
    result = summarize(predictions, labels, services)
    for session in result["sessions"]:
        windows = session["system_windows"]
        prefix = [w for w in windows if w["phase"] == "pre_injection"]
        positive = [w for w in windows if w["phase"] == "injection_overlap"]
        session["alarm_before_injection"] = any(w["alarm"] is True for w in prefix)
        session["prefix_unknown_windows"] = sum(w["alarm"] is None for w in prefix)
        session["clean_event_detected"] = bool(positive) and any(w["alarm"] is True for w in positive) and not session["alarm_before_injection"]
        session["fully_observed_clean_event_detected"] = session["clean_event_detected"] and not session["prefix_unknown_windows"]
    methods = []
    for method in METHODS:
        sessions = [s for s in result["sessions"] if s["method"] == method]
        require(len(sessions) == 6, "Six sessions must remain in every method")
        faults = [s for s in sessions if not s["healthy_control"]]
        require(len(faults) == 3, "Three fault sessions required")
        metric = counts([w for s in sessions for w in s["system_windows"]])
        require((metric["negative_windows"], metric["positive_windows"], metric["excluded_recovery_or_unknown"]) == (45, 9, 18), "Pilot phase accounting differs")
        metric.update(method=method, clean_event_detection_count=sum(s["clean_event_detected"] for s in faults),
            fully_observed_clean_event_detection_count=sum(s["fully_observed_clean_event_detected"] for s in faults),
            fault_sessions_with_any_positive_alarm=sum(s["system"]["true_positive"] > 0 for s in faults),
            fault_sessions_with_prefix_alarm=sum(s["alarm_before_injection"] for s in faults),
            negative_decision_coverage=(metric["false_positive"]+metric["true_negative"])/metric["negative_windows"],
            positive_decision_coverage=(metric["true_positive"]+metric["false_negative"])/metric["positive_windows"])
        methods.append(metric)
    result.update(methods=methods, scope="technical and exploratory matched development pilot, one pair per case",
        labels_joined_after_predictions=True, candidate_selection="none; await replicated development campaign",
        final_model_freeze=False, final_blind_test=False)
    return result


def evaluate(path, output):
    path, output = pilot.pilot_path(path), frozen.model_path(output)
    require(not output.exists(), "Pilot evaluation output already exists; preserve it")
    require(pilot.verify_collection(path)["ready_for_processing"], "Pilot is incomplete")
    dataset = pilot.OUTPUTS / path.name
    verify_processed(dataset)
    plan, state = read(path / "pilot.json"), read(path / "collection.json")
    require(pilot.model_binding() == plan["frozen_model"], "Frozen model changed after pilot registration")
    record_processing = read(dataset / "processing.json")
    require(record_processing["source"]["fingerprint"] == plan["source"]["fingerprint"] and
        set(record_processing["selected_runs"]) == {r["run_path"] for r in state["sessions"]}, "Pilot prepared selection/source differs")
    features = dataset / "features"
    feature_record = read(features / "manifest.json")
    ids = sorted("bank:" + read(Path(r["run_path"]) / "manifest.json")["run_id"] for r in state["sessions"])
    services = feature_record["policy"]["bank_services"]
    with shared.owner("score_matched_r2_pilot", output):
        # Bundle is locally generated and hash-verified before unpickling.
        models = joblib.load(pilot.BUNDLE / "models.joblib")
        require(set(models) == {(s, m) for s in services for m in METHODS}, "Model inventory differs")
        output.mkdir(parents=True, exist_ok=False)
        record = {"schema": "bank-matched-r2-pilot-evaluation/1.0", "status": "scoring", "created_at_utc": utc(),
            "pilot": str(path), "pilot_sha256": file_hash(path / "pilot.json"),
            "collection_sha256": file_hash(path / "collection.json"), "input_processing_sha256": file_hash(dataset / "processing.json"),
            "bundle": str(pilot.BUNDLE), "model_manifest_sha256": file_hash(pilot.BUNDLE / "manifest.json"),
            "source_sha256": {n: file_hash(REPO / n) for n in SOURCES},
            "model_refitted": False, "thresholds_changed": False, "final_blind_test": False}
        atomic_json(output / "manifest.json", record)
        try:
            predictions = []
            for service in services:
                rows = frozen.numeric_rows(features, service, ids)
                require(len(rows) == 72 and all(w["partition"] == "development_only" for w, _ in rows), "Pilot numeric role/window accounting differs")
                for method in METHODS:
                    predictions.extend(frozen.predict_batch(models[(service, method)], rows))
            require(len(predictions) == 1440, "Pilot prediction count differs")
            with (output / "predictions.jsonl").open("x", encoding="utf-8") as stream:
                for row in predictions:
                    stream.write(json.dumps(row, allow_nan=False) + "\n")
            # First access to the feature evaluation labels: scores are on disk.
            labels = [json.loads(line) for line in (features / "evaluation-labels.jsonl").read_text(encoding="utf-8").splitlines()]
            require({r["session_id"] for r in labels} == set(ids) and all(r["partition"] == "development_only" for r in labels), "Pilot labels crossed roles")
            result = summarize_pilot(predictions, labels, services)
            atomic_json(output / "metrics.json", result)
            models_history = frozen.protect_history()
            require(file_hash(pilot.BUNDLE / "manifest.json") == record["model_manifest_sha256"], "Frozen model changed while scoring")
            require(record["source_sha256"] == {n: file_hash(REPO / n) for n in SOURCES}, "Pilot scorer changed during evaluation")
            with zipfile.ZipFile(output / "evaluation-sources.zip", "x", zipfile.ZIP_DEFLATED) as archive:
                for name in SOURCES:
                    archive.write(REPO / name, name)
            record.update(status="completed", finished_at_utc=utc(), predictions=len(predictions),
                decided_predictions=sum(r["alarm"] is not None for r in predictions), protected_history=models_history)
            shared.finish(output, record)
        except BaseException as error:
            record.update(status="failed", error=str(error))
            atomic_json(output / "manifest.json", record)
            raise
    return verify(output)


def verify(output):
    output = frozen.model_path(output)
    record = shared.verify_files(output, "bank-matched-r2-pilot-evaluation/1.0", "completed")
    path = pilot.pilot_path(record["pilot"])
    require(file_hash(path / "pilot.json") == record["pilot_sha256"] and file_hash(path / "collection.json") == record["collection_sha256"], "Pilot evaluation binding changed")
    require(file_hash(Path(record["bundle"]) / "manifest.json") == record["model_manifest_sha256"], "Evaluated model changed")
    frozen.verify_bundle(record["bundle"])
    verify_processed(pilot.OUTPUTS / path.name)
    require(file_hash(pilot.OUTPUTS / path.name / "processing.json") == record["input_processing_sha256"], "Evaluation inputs changed")
    return {"passed": True, "predictions": record["predictions"], "decided_predictions": record["decided_predictions"],
        "methods": read(output / "metrics.json")["methods"], "final_blind_test": False, "output": str(output)}
