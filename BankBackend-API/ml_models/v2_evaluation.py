"""Retrospective V2 development comparison; predictions are sealed before label joining."""
import json
import os
import zipfile
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path

import joblib
import numpy as np
import pyarrow.parquet as pq

from experiments.collection_campaign import BATCH_LOCK, LOCK, file_hash, read, require
from experiments.protocol import REPO, atomic_json
from ml_models.evaluation import counts, injection_phase, summarize
from ml_models.study import environment, utc
from ml_models.v2_detectors import METHODS, guard_eligibility
from ml_models.v2_training import (SOURCES as TRAINING_SOURCES, file_inventory, identity,
    output_path, process_alive, protected_v1, registered_inputs, verify_v2)

EVAL_SOURCES = ("ml_models/v2_evaluation.py", "scripts/evaluate_anomaly_v2.py",
    "ml_models/evaluation.py", "ml_models/v2_detectors.py", "ml_models/v2_training.py", "requirements-ml.txt")


def model_inventory(bundle):
    return {p.name: file_hash(p) for p in bundle.iterdir() if p.is_file()}


@contextmanager
def evaluation_owner(output, bundle):
    require(not LOCK.exists() and not BATCH_LOCK.exists(), "An experiment or offline batch owns the environment")
    owner = {"kind": "v2-development-evaluation", "pid": os.getpid(), "output_path": str(output),
        "bundle_path": str(bundle), "started_at_utc": utc()}
    BATCH_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with BATCH_LOCK.open("x", encoding="utf-8") as stream:
        json.dump(owner, stream)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        require(not LOCK.exists(), "A measurement acquired the environment concurrently")
        yield
    finally:
        require(read(BATCH_LOCK) == owner, "Evaluation lock ownership changed")
        BATCH_LOCK.unlink()


def admit_evaluation(bundle):
    verify_v2(bundle)  # Always before deserializing a local model.
    frozen = read(bundle / "manifest.json")
    require(environment() == frozen["environment"], "Evaluation runtime differs from training")
    context = registered_inputs(frozen["registration_path"])
    require(file_hash(context["registration_path"]) == frozen["registration_sha256"] and
        context["registration"]["protocol_sha256"] == frozen["protocol_sha256"], "Evaluation protocol differs from model")
    require(context["registration"]["input_bindings_sha256"] == frozen["input_bindings_sha256"], "Evaluation collection differs from training")
    with zipfile.ZipFile(bundle / "model-sources.zip") as archive:
        require(archive.testzip() is None and all(archive.read(name) == (REPO / name).read_bytes()
            for name in TRAINING_SOURCES), "Current training/scoring source differs from frozen bundle")
    selected = read(context["dataset"] / "selection.json")["admitted_sessions"]
    spec = context["spec"]
    control, fault = set(spec["input"]["development_control_ordinals"]), set(spec["input"]["development_fault_ordinals"])
    wanted = control | fault
    require(len(control) == len(fault) == 4 and not control & fault, "Development protocol requires four complete pairs")
    sessions = {"bank:"+r["run_id"]: r for r in selected if r["ordinal"] in wanted}
    require(len(sessions) == 8 and {r["ordinal"] for r in sessions.values()} == wanted and
        all(r["role"] == "development_only" for r in sessions.values()), "Development session selection differs")
    prepared = read(context["dataset"] / "prepared/manifest.json")
    metadata = {r["session_id"]: r for r in prepared["sessions"] if r["session_id"] in sessions}
    require(set(metadata) == set(sessions), "Development prepared sessions missing")
    pairs = defaultdict(list)
    for sid, info in metadata.items():
        config = info["config"]
        require(info["role"] == "development_only" and info["source"] == "bank", "Foreign development partition")
        require(bool(config.get("fault")) == (sessions[sid]["ordinal"] in fault), "Fault/control assignment differs")
        group = config.get("comparison_group")
        require(group, "Unpaired development session")
        pairs[group].append(config["comparison_condition"])
    require(len(pairs) == 4 and all(sorted(conditions) == ["control", "treatment"] for conditions in pairs.values()), "Incomplete control/fault pairs")
    context.update(development_sessions=sessions, development_metadata=metadata)
    protected_v1()
    return context, frozen


def load_development(context):
    features = context["dataset"] / "features"
    ids = sorted(context["development_sessions"])
    windows = pq.read_table(features / "windows.parquet", filters=[("session_id", "in", ids)]).to_pylist()
    vectors = pq.read_table(features / "bank-matrix.parquet", filters=[("session_id", "in", ids)]).to_pylist()
    index = {identity(r): r for r in vectors}
    require(len(index) == len(vectors) and len({identity(w) for w in windows}) == len(windows), "Duplicate development keys")
    require(set(index) == {identity(w) for w in windows}, "Development window/matrix mismatch")
    services = set(context["features"]["policy"]["bank_services"])
    groups = defaultdict(set)
    for w in windows:
        require(w["partition"] == "development_only" and w["source"] == "bank" and w["service"] in services, "Unexpected development role/service")
        require(w["maximum_used_unix_ns"] is None or w["maximum_used_unix_ns"] <= w["asof_unix_ns"], "Future development observation")
        groups[w["session_id"]].add((w["service"], w["window_index"]))
        w["quality"] = json.loads(w["quality_json"])
    require(set(groups) == set(ids), "Missing development session windows")
    for sid, info in context["development_metadata"].items():
        count = (info["end_unix_ns"]-info["start_unix_ns"])//(context["spec"]["features"]["window_seconds"]*10**9)
        require(count > 0 and groups[sid] == {(service, n) for service in services for n in range(count)}, "Incomplete service/window accounting")
    return sorted(windows, key=identity), index


def predict(models, context, frozen, windows, vectors):
    names = frozen["feature_names"]
    hybrid = next(r for r in context["spec"]["methods"] if r["id"] == "hybrid_if_guards")
    result = []
    for ordinal, window in enumerate(windows, 1):
        vector = vectors[identity(window)]
        values = {name: vector[name] for name in names}  # Never pass labels, keys or configuration to a model.
        eligibility = {head: guard_eligibility(window, values, feature)
            for head, feature in hybrid["guard_features"].items()}
        for method in METHODS:
            prediction = models[(window["service"], method)].predict_one(values,
                window["eligible_for_bank_scoring"], {h: ok for h, (ok, reason) in eligibility.items()}
                if method == "hybrid_if_guards" else None)
            result.append({**{name: window[name] for name in ("session_id", "service", "window_index", "asof_unix_ns", "window_start_unix_ns")},
                **prediction, "complete_vector_eligible": window["eligible_for_bank_scoring"],
                "missing_features": [name for name in names if values[name] is None],
                "guard_availability": {h: {"available": ok, "reason": reason} for h, (ok, reason) in eligibility.items()}
                    if method == "hybrid_if_guards" else {}})
        if ordinal % 150 == 0:
            print(json.dumps({"phase": "development_scoring", "completed_service_windows": ordinal, "total": len(windows)}), flush=True)
    require(len(result) == len(windows)*len(METHODS), "Prediction accounting differs")
    return result


def select_candidate(methods, spec):
    rules = spec["candidate_selection"]
    choices = []
    for method in methods:
        method["selection_eligible_method"] = method["method"] in rules["eligible_method_ids"]
        failures = []
        for name, value, boundary, minimum in (
            ("false_alarm_fraction_among_decided_negative", method["false_alarm_fraction_among_decided_negative"], rules["maximum_false_alarm_fraction_of_decided_negative_windows"], False),
            ("negative_decision_coverage", method["negative_decision_coverage"], rules["minimum_negative_decision_coverage"], True),
            ("positive_decision_coverage", method["positive_decision_coverage"], rules["minimum_positive_decision_coverage"], True)):
            if value is None or (value < boundary if minimum else value > boundary):
                failures.append({"metric": name, "observed": value, "required": (">=" if minimum else "<=")+str(boundary)})
        method["engineering_target_failures"] = failures
        method["qualifies_as_development_candidate"] = method["selection_eligible_method"] and not failures
        if method["qualifies_as_development_candidate"]:
            choices.append(method)
    choices.sort(key=lambda m: (-m["clean_event_detection_count"], -m["macro_positive_alarm_fraction"],
        m["false_alarm_fraction_among_decided_negative"], -m["positive_decision_coverage"],
        0 if m["method"] == "directional_robust" else 1))
    return {"status": "development_candidate_selected" if choices else "no_qualifying_candidate",
        "selected_method": choices[0]["method"] if choices else None,
        "qualifying_methods_in_order": [m["method"] for m in choices],
        "rules": rules, "final_model_freeze": False, "independent_test_success_claimed": False}


def summarize_development(predictions, labels, services, spec):
    require({identity(r) for r in labels} == {identity(r) for r in predictions}, "Evaluation label keys differ from predictions")
    summary = summarize(predictions, labels, services)
    label_map = {identity(r): r for r in labels}
    by_session_method = defaultdict(list)
    for p in predictions:
        by_session_method[(p["session_id"], p["method"])].append(p)
    for session in summary["sessions"]:
        system = session["system_windows"]
        prefix = [w for w in system if w["phase"] == "pre_injection"]
        positive = [w for w in system if w["phase"] == "injection_overlap"]
        session["alarm_before_injection"] = any(w["alarm"] is True for w in prefix)
        session["pre_injection_unknown_windows"] = sum(w["alarm"] is None for w in prefix)
        session["clean_event_detected"] = bool(positive) and any(w["alarm"] is True for w in positive) and not session["alarm_before_injection"]
        rows = by_session_method[(session["session_id"], session["method"])]
        opportunities = [p["asof_unix_ns"] for p in rows if any(h["score"] is not None for h in p["heads"].values()) and
            injection_phase(label_map[identity(p)], p["window_start_unix_ns"], p["asof_unix_ns"]) == "injection_overlap"]
        onset = label_map[identity(rows[0])].get("inject_start_unix_ns")
        session["first_service_decision_opportunity_seconds_from_injection"] = session["first_score_opportunity_seconds_from_injection"]
        session["first_score_opportunity_seconds_from_injection"] = (min(opportunities)-onset)/1e9 if opportunities else None
    methods = []
    for method in METHODS:
        sessions = [s for s in summary["sessions"] if s["method"] == method]
        rows = [w for s in sessions for w in s["system_windows"]]
        metrics = counts(rows)
        neg, pos = metrics["negative_windows"], metrics["positive_windows"]
        metrics["negative_decision_coverage"] = (metrics["false_positive"]+metrics["true_negative"])/neg if neg else None
        metrics["positive_decision_coverage"] = (metrics["true_positive"]+metrics["false_negative"])/pos if pos else None
        metrics["false_alarm_fraction_over_all_negative"] = metrics["false_positive"]/neg if neg else None
        faults = [s for s in sessions if s["system"]["positive_windows"]]
        require(len(faults) == 4, "Four fault episodes must remain represented")
        metrics["macro_positive_alarm_fraction"] = float(np.mean([s["system"]["positive_alarm_fraction_including_abstentions"] for s in faults]))
        metrics["clean_event_detection_count"] = sum(s["clean_event_detected"] for s in faults)
        metrics["fault_sessions_with_any_positive_alarm"] = sum(s["system"]["true_positive"] > 0 for s in faults)
        metrics["fault_sessions_with_prefix_alarm"] = sum(s["alarm_before_injection"] for s in faults)
        relevant = [p for p in predictions if p["method"] == method]
        metrics["service_predictions"] = len(relevant)
        metrics["service_decided_predictions"] = sum(p["alarm"] is not None for p in relevant)
        metrics["head_availability"] = dict(Counter(head for p in relevant for head, h in p["heads"].items() if h["score"] is not None))
        metrics["triggered_heads"] = dict(Counter(head for p in relevant for head in p["triggered_heads"]))
        methods.append({"method": method, **metrics})
    selection = select_candidate(methods, spec)
    summary.update(scope="retrospective development only", methods=methods, selection=selection,
        first_scoring_opportunity="Earliest injection-overlap window end with any available head; event time, not online delivery",
        clean_event_semantics="Observed positive alarm with no observed prefix alarm; prefix abstentions remain explicitly reported",
        paired_comparisons_not_independent=True, labels_joined_after_predictions=True)
    return summary


def evaluate_v2(bundle, output):
    bundle, output = Path(bundle).resolve(), output_path(output)
    require(not output.exists() and output != bundle, "Use a new separate evaluation output; no overwrite or retry")
    with evaluation_owner(output, bundle):
        context, frozen = admit_evaluation(bundle)
        before = model_inventory(bundle)
        output.mkdir(parents=True, exist_ok=False)
        record = {"schema": "bank-v2-development-evaluation/1.0", "status": "evaluating", "started_at_utc": utc(),
            "bundle_path": str(bundle), "frozen_manifest_sha256": file_hash(bundle / "manifest.json"),
            "bundle_files_sha256": before, "input_collection": str(context["dataset"]),
            "input_bindings_sha256": frozen["input_bindings_sha256"], "environment": environment(),
            "development_sessions": context["development_sessions"], "protocol_revision": context["spec"]["revision"],
            "model_refitted": False, "thresholds_changed": False, "final_blind_test": False,
            "labels_joined_after_predictions": False}
        atomic_json(output / "manifest.json", record)
        try:
            source_bytes = {name: (REPO / name).read_bytes() for name in EVAL_SOURCES}
            with zipfile.ZipFile(output / "evaluation-sources.zip", "x", zipfile.ZIP_DEFLATED) as archive:
                for name, data in source_bytes.items():
                    archive.writestr(name, data)
            models = joblib.load(bundle / "models.joblib")  # Our own local bundle, already hash/source/runtime checked.
            expected = {(s["service"], m["method"]): m for s in frozen["services"] for m in s["models"]}
            require(set(models) == set(expected) and all(models[k].metadata() == v for k, v in expected.items()), "Serialized model inventory/metadata differs")
            windows, vectors = load_development(context)
            predictions = predict(models, context, frozen, windows, vectors)
            atomic_json(output / "predictions.json", predictions)
            atomic_json(output / "predictions-seal.json", {"predictions_sha256": file_hash(output / "predictions.json"),
                "sealed_at_utc": utc(), "evaluation_labels_parsed": False})
            print(json.dumps({"phase": "predictions_sealed_before_label_join", "prediction_rows": len(predictions)}), flush=True)
            # First semantic read of the evaluation-label table: predictions are already sealed on disk.
            label_file = context["dataset"] / "features/evaluation-labels.jsonl"
            labels = [json.loads(line) for line in label_file.read_text(encoding="utf-8").splitlines()]
            labels = [r for r in labels if r["session_id"] in context["development_sessions"]]
            require(all(r["partition"] == "development_only" for r in labels), "A label changed partition")
            summary = summarize_development(predictions, labels, context["features"]["policy"]["bank_services"], context["spec"])
            atomic_json(output / "evaluation.json", summary)
            atomic_json(output / "selection.json", summary["selection"])
            require(model_inventory(bundle) == before and all(models[k].metadata() == v for k, v in expected.items()), "Scoring changed the frozen models")
            verify_v2(bundle)
            file_inventory(context["dataset"], frozen["input_bindings_sha256"])
            require(all((REPO / name).read_bytes() == value for name, value in source_bytes.items()), "Evaluation code changed during scoring")
            protected_v1()
            record.update(status="completed", completed_at_utc=utc(), labels_joined_after_predictions=True,
                prediction_rows=len(predictions), decided_prediction_rows=sum(p["alarm"] is not None for p in predictions),
                label_sha256=file_hash(label_file), selection_status=summary["selection"]["status"])
            record["outputs_sha256"] = {p.name: file_hash(p) for p in output.iterdir() if p.is_file() and p.name != "manifest.json"}
            atomic_json(output / "manifest.json", record)
            atomic_json(output / "evaluation-seal.json", {"manifest_sha256": file_hash(output / "manifest.json")})
            return verify_evaluation_v2(output)
        except BaseException as error:
            record.update(status="interrupted" if isinstance(error, KeyboardInterrupt) else "failed", error=str(error) or type(error).__name__)
            atomic_json(output / "manifest.json", record)
            raise


def verify_evaluation_v2(output):
    output = output_path(output)
    record = read(output / "manifest.json")
    require(record["schema"] == "bank-v2-development-evaluation/1.0" and record["status"] == "completed", "Development evaluation incomplete")
    require(file_hash(output / "manifest.json") == read(output / "evaluation-seal.json")["manifest_sha256"], "Evaluation manifest checksum mismatch")
    file_inventory(output, record["outputs_sha256"])
    require(record["labels_joined_after_predictions"] and not record["model_refitted"] and not record["thresholds_changed"] and not record["final_blind_test"], "Evaluation scope differs")
    bundle = Path(record["bundle_path"])
    verify_v2(bundle)
    require(model_inventory(bundle) == record["bundle_files_sha256"], "Frozen bundle changed after evaluation")
    file_inventory(Path(record["input_collection"]), record["input_bindings_sha256"])
    require(read(output / "predictions-seal.json")["predictions_sha256"] == file_hash(output / "predictions.json"), "Prediction seal differs")
    summary = read(output / "evaluation.json")
    require(len(summary["methods"]) == len(METHODS) and {m["method"] for m in summary["methods"]} == set(METHODS), "Method result inventory differs")
    recomputed = select_candidate(json.loads(json.dumps(summary["methods"])), read(bundle / "protocol.json"))
    require(recomputed == summary["selection"] == read(output / "selection.json"), "Candidate selection differs from registered rule")
    predictions = read(output / "predictions.json")
    require(len(predictions) == record["prediction_rows"] > 0 and len({(identity(p), p["method"]) for p in predictions}) == len(predictions), "Prediction count/key accounting differs")
    return {"passed": True, "status": record["status"], "prediction_rows": record["prediction_rows"],
        "decided_prediction_rows": record["decided_prediction_rows"], "selection": summary["selection"],
        "final_blind_test": False, "output": str(output)}


def recover_evaluation(output):
    output = output_path(output)
    owner = read(BATCH_LOCK)
    require(owner.get("kind") == "v2-development-evaluation" and Path(owner["output_path"]).resolve() == output, "Lock belongs to another operation")
    require(type(owner["pid"]) is int and owner["pid"] > 0 and not process_alive(owner["pid"]), "Evaluation owner is alive or invalid")
    require(not LOCK.exists(), "An experiment owns the environment")
    result = {"status": "interrupted", "retry_allowed": False}
    if (output / "manifest.json").exists():
        record = read(output / "manifest.json")
        if record["status"] == "completed":
            result = verify_evaluation_v2(output)
        else:
            record.update(status="interrupted", recovered_at_utc=utc())
            atomic_json(output / "manifest.json", record)
    require(read(BATCH_LOCK) == owner, "Evaluation lock changed")
    BATCH_LOCK.unlink()
    return result
