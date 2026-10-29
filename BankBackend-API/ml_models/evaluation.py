"""Evaluate frozen models; injection labels are joined only after inference."""
import json
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

import joblib
import numpy as np
import pyarrow.parquet as pq

from experiments.protocol import REPO, atomic_json
from ml_data.features import KEYS, bank_partition, verify_features
from ml_data.prepare import sha256
from ml_models.study import environment, guard, matrix, new_output, seal, utc, verify_study


KEY_NAMES = [name for name, _ in KEYS]


def identity(row):
    return tuple(row[name] for name in KEY_NAMES)


def injection_phase(label, window_start, asof):
    if label.get("healthy_control"):
        return "healthy_control"
    start, end = label.get("inject_start_unix_ns"), label.get("inject_end_unix_ns")
    if start is None or end is None:
        return "unknown"
    if asof <= start:
        return "pre_injection"
    if window_start < end and asof > start:
        return "injection_overlap"
    return "recovery_unknown"


def system_decision(rows, expected_services):
    observed = [row for row in rows if row["alarm"] is not None]
    if any(row["alarm"] for row in observed):
        return True
    return False if {row["service"] for row in observed} == set(expected_services) else None


def counts(rows):
    result = Counter(total_windows=len(rows), decided_windows=0, abstained_windows=0, positive_windows=0,
        negative_windows=0, true_positive=0, false_positive=0, true_negative=0, false_negative=0,
        abstained_positive=0, abstained_negative=0, excluded_recovery_or_unknown=0)
    for row in rows:
        alarm, phase = row["alarm"], row["phase"]
        result["abstained_windows" if alarm is None else "decided_windows"] += 1
        positive = phase == "injection_overlap"
        negative = phase in {"healthy_control", "pre_injection"}
        if not (positive or negative):
            result["excluded_recovery_or_unknown"] += 1
            continue
        result["positive_windows" if positive else "negative_windows"] += 1
        if alarm is None:
            result["abstained_positive" if positive else "abstained_negative"] += 1
        else:
            result[("true_positive" if alarm else "false_negative") if positive else ("false_positive" if alarm else "true_negative")] += 1
    decided_neg = result["false_positive"]+result["true_negative"]
    result = dict(result)
    result["false_alarm_fraction_among_decided_negative"] = result["false_positive"]/decided_neg if decided_neg else None
    result["positive_alarm_fraction_including_abstentions"] = result["true_positive"]/result["positive_windows"] if result["positive_windows"] else None
    return result


def summarize(predictions, labels, services):
    by_method_session = defaultdict(list)
    service_groups = defaultdict(list)
    label_by_key = {identity(row): row for row in labels}
    if len(label_by_key) != len(labels):
        raise ValueError("Duplicate evaluation label keys")
    for prediction in predictions:
        label = label_by_key[identity(prediction)]
        row = {**prediction, "phase": injection_phase(label, prediction["window_start_unix_ns"], prediction["asof_unix_ns"])}
        service_groups[(row["method"], row["session_id"], row["service"])].append(row)
        by_method_session[(row["method"], row["session_id"])].append(row)
    sessions = []
    for (method, session_id), rows in sorted(by_method_session.items()):
        grouped = defaultdict(list)
        for row in rows:
            grouped[(row["window_index"], row["asof_unix_ns"])].append(row)
        system = []
        for (index, asof), group in sorted(grouped.items()):
            if len(group) != len(services) or len({row["service"] for row in group}) != len(services):
                raise ValueError("Incomplete service window accounting")
            if len({row["phase"] for row in group}) != 1:
                raise ValueError("Inconsistent injection labels across services")
            system.append({"window_index": index, "asof_unix_ns": asof, "phase": group[0]["phase"],
                "alarm": system_decision(group, services), "scored_services": sum(row["alarm"] is not None for row in group),
                "alarmed_services": sorted(row["service"] for row in group if row["alarm"] is True)})
        label = label_by_key[identity(rows[0])]
        detections = [row["asof_unix_ns"] for row in system if row["phase"] == "injection_overlap" and row["alarm"] is True]
        opportunities = [row["asof_unix_ns"] for row in system if row["phase"] == "injection_overlap" and row["scored_services"] > 0]
        sessions.append({"method": method, "session_id": session_id, "healthy_control": label["healthy_control"],
            "root_service": label["root_service"], "fault_type": label["fault_type"],
            "system": counts(system), "system_windows": system,
            "service_window_coverage": {"scored": sum(row["alarm"] is not None for row in rows), "total": len(rows)},
            "first_alarm_delay_seconds_from_injection": (min(detections)-label["inject_start_unix_ns"])/1e9 if detections else None,
            "first_score_opportunity_seconds_from_injection": (min(opportunities)-label["inject_start_unix_ns"])/1e9 if opportunities else None,
            "per_service": {service: counts(service_groups[(method, session_id, service)]) for service in services}})
    return {"target": "System alarm against injection overlap, not observed-impact ground truth or root-cause accuracy",
        "delay_semantics": "Event-time window end minus injection onset, includes warm-up unavailability; no ingestion or online runtime delay",
        "sessions": sessions, "ranking_evaluated": False, "scientific_sufficiency_claimed": False}


def evaluate_study(bundle, output, test_features=None):
    guard()
    bundle = Path(bundle).resolve()
    verify_study(bundle)
    frozen = json.loads((bundle / "manifest.json").read_text())
    if environment() != frozen["environment"]:
        raise ValueError("Model runtime differs from recorded package/Python versions")
    training = Path(frozen["feature_path"])
    verify_features(training)
    if sha256(training / "manifest.json") != frozen["feature_manifest_sha256"]:
        raise ValueError("Feature manifest changed since fitting")
    features = Path(test_features).resolve() if test_features is not None else training
    admission = None
    if test_features is not None:
        from ml_models.heldout import admit_separate_test
        verify_features(features)
        admission = admit_separate_test(bundle, frozen, training, features,
            json.loads((training / "manifest.json").read_text()), json.loads((features / "manifest.json").read_text()))
    feature_record = json.loads((features / "manifest.json").read_text())
    services = feature_record["policy"]["bank_services"]
    windows = [row for row in pq.read_table(features / "windows.parquet").to_pylist() if row["source"] == "bank" and row["partition"] == "test"]
    if not windows:
        raise ValueError("No Bank test windows; an empty evaluation is not a successful test")
    source_hash = sha256(bundle / "manifest.json")
    evaluation_feature_hash = sha256(features / "manifest.json")
    output = new_output(output, bundle)
    record = {"status": "evaluating", "started_at_utc": utc(), "bundle_path": str(bundle),
        "frozen_manifest_sha256": source_hash, "frozen_at_utc": frozen["frozen_at_utc"],
        "feature_manifest_sha256": frozen["feature_manifest_sha256"], "environment": environment(),
        "evaluation_feature_path": str(features.resolve()), "evaluation_feature_manifest_sha256": evaluation_feature_hash,
        "separate_test_features": test_features is not None, "admission": admission,
        "model_refitted": False, "thresholds_changed": False}
    atomic_json(output / "manifest.json", record)
    try:
        # Only a locally generated, hash-checked bundle is intended here. Never load downloaded joblib files.
        models = joblib.load(bundle / "models.joblib")
        predictions = []
        for service in services:
            test, test_keys = bank_partition(features, "test", service)
            values = matrix(test)
            for method in frozen["policy"]["methods"]:
                detector = models[(service, method)]
                scores, alarms, tails = detector.decisions(values)
                scaled = np.abs((values-detector.center)/detector.scale)
                for index, key in enumerate(test_keys.to_pylist()):
                    explanation = sorted(zip(detector.names, scaled[index].tolist()), key=lambda pair: (-pair[1], pair[0]))[:3]
                    predictions.append({**key, "method": method, "score": float(scores[index]),
                        "threshold": detector.threshold, "alarm": bool(alarms[index]), "calibration_upper_tail_rank": float(tails[index]),
                        "baseline_deviations": [{"feature": name, "scaled_absolute_deviation": value} for name, value in explanation],
                        "explanation_note": "Training-relative deviations; not Isolation Forest feature attribution or causal evidence"})
        scored = {(identity(row), row["method"]): row for row in predictions}
        predictions = []
        for row in windows:
            key = {name: row[name] for name in KEY_NAMES}
            for method in frozen["policy"]["methods"]:
                prediction = scored.get((identity(key), method))
                if (prediction is not None) != row["eligible_for_bank_scoring"]:
                    raise ValueError("Prediction coverage differs from feature quality eligibility")
                predictions.append({**key, "window_start_unix_ns": row["window_start_unix_ns"],
                    **(prediction or {"method": method, "score": None, "threshold": None, "alarm": None,
                        "abstention_reason": "feature_quality_or_history_unavailable", "quality": json.loads(row["quality_json"])})})
        atomic_json(output / "predictions.json", predictions)
        # First label read: all model outputs already exist. Labels cannot change scores.
        labels = [json.loads(line) for line in (features / "evaluation-labels.jsonl").read_text().splitlines()]
        labels = [row for row in labels if row["partition"] == "test" and row["service"] in services]
        summary = summarize(predictions, labels, services)
        atomic_json(output / "evaluation.json", summary)
        if sha256(bundle / "manifest.json") != source_hash:
            raise ValueError("Frozen model bundle changed during evaluation")
        verify_study(bundle)
        if sha256(features / "manifest.json") != evaluation_feature_hash or sha256(training / "manifest.json") != frozen["feature_manifest_sha256"]:
            raise ValueError("An input feature manifest changed during evaluation")
        with zipfile.ZipFile(output / "evaluation-sources.zip", "w", zipfile.ZIP_DEFLATED) as archive:
            for name in ("ml_models/evaluation.py", "ml_models/heldout.py", "ml_models/detectors.py", "scripts/train_anomaly_models.py"):
                archive.write(REPO / name, name)
        record["status"], record["completed_at_utc"] = "completed", utc()
        record["prediction_rows"] = len(predictions)
        record["scored_rows"] = sum(row["alarm"] is not None for row in predictions)
        record["abstained_rows"] = record["prediction_rows"]-record["scored_rows"]
        seal(output, record)
        return record
    except BaseException as error:
        record["status"], record["error"] = "failed", str(error)
        atomic_json(output / "manifest.json", record)
        raise


def verify_evaluation(path):
    path = Path(path).resolve()
    record = json.loads((path / "manifest.json").read_text())
    if record["status"] != "completed":
        raise ValueError("Evaluation incomplete")
    if record["prediction_rows"] <= 0:
        raise ValueError("Empty test evaluation")
    for name, checksum in record["outputs_sha256"].items():
        file = (path / name).resolve()
        if not file.is_relative_to(path) or sha256(file) != checksum:
            raise ValueError("Evaluation checksum mismatch")
    bundle = Path(record["bundle_path"])
    verify_study(bundle)
    if sha256(bundle / "manifest.json") != record["frozen_manifest_sha256"]:
        raise ValueError("Evaluation no longer refers to the frozen model")
    if "evaluation_feature_path" in record:
        features = Path(record["evaluation_feature_path"])
        if record.get("separate_test_features"):
            verify_features(features)
        if sha256(features / "manifest.json") != record["evaluation_feature_manifest_sha256"]:
            raise ValueError("Evaluation feature manifest changed")
    return {"passed": True, "prediction_rows": record["prediction_rows"], "scored_rows": record["scored_rows"], "abstained_rows": record["abstained_rows"]}
