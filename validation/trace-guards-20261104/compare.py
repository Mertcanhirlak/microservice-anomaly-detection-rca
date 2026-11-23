"""Compare independent trace latency/error guards on sealed development records."""

from collections import defaultdict
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "cpu-study-review-20261104"))

from review import (BUNDLE, CPU, FOLLOWUP, METHOD, SCHEMA, atomic_json, file_hash,
                    inputs, jsonl, r2, read, require, session_summary, trace_p95,
                    upper_p95, verify_processed)
from experiments.protocol import REPO
from ml_models.evaluation import injection_phase, system_decision
from ml_models.matched_pilot_evaluation import verify as verify_followup
from ml_models.v2_detectors import combine_decisions, guard_eligibility

ERROR = "trace_error_fraction"


def trace_errors(features, services, sessions):
    return {inputs.identity(row): row[ERROR]
            for service in services
            for window, row in r2.numeric_rows(features, service, sessions)
            if guard_eligibility(window, row, ERROR)[0]}


def error_limits(services):
    approved = set(read(BUNDLE / "registration.json")["plans"]["joint"]["approved"]["validation"])
    selection = read(inputs.DEFAULT_INPUTS / "selection.json")["sessions"]
    require(approved == {r["session_id"] for r in selection if r["partition"] == "validation"}
            and len(approved) == 24, "Calibration inventory differs")
    rows = trace_errors(inputs.DEFAULT_INPUTS, services, approved)
    require({key[0] for key in rows} == approved, "Calibration sessions missing")
    by_service = defaultdict(list)
    for key, value in rows.items():
        by_service[key[1]].append(value)
    require(set(by_service) == set(services), "Calibration services missing")
    return {s: {"threshold": max(v), "observed_windows": len(v)} for s, v in sorted(by_service.items())}


def exceeds(value, threshold):
    return value > threshold if value is not None else None


def compare(dataset, evaluation, services, latency_limits, errors_limits, cpu_metrics=None):
    features = dataset / "features"
    labels = {inputs.identity(r): r for r in jsonl(features / "evaluation-labels.jsonl")}
    predictions = [r for r in jsonl(evaluation / "predictions.jsonl") if r["method"] == METHOD]
    require({inputs.identity(r) for r in predictions} == labels.keys() and len(predictions) == len(labels),
            "Evaluation identities differ")
    sessions = {r["session_id"] for r in predictions}
    latency, errors = trace_p95(dataset), trace_errors(features, services, sessions)
    groups = defaultdict(list)
    for row in predictions:
        groups[row["session_id"], row["window_index"]].append(row)
    phases = {(d["session"], w["window_index"]): w["phase"]
              for d in cpu_metrics["sessions"] for w in d["windows"]} if cpu_metrics else None
    conditions = {}
    decisions = defaultdict(lambda: defaultdict(list))
    for (sid, wi), group in sorted(groups.items()):
        require({r["service"] for r in group} == set(services), "Incomplete service group")
        first = group[0]
        label = labels[inputs.identity(first)]
        conditions[sid] = {"healthy_control": label["healthy_control"], "source": label["root_service"]}
        phase = phases[sid, wi] if phases is not None else injection_phase(
            label, first["window_start_unix_ns"], first["asof_unix_ns"])
        heads = {"p95": [], "error": [], "p95_or_error": []}
        for r in group:
            key, service = inputs.identity(r), r["service"]
            high_latency = exceeds(latency.get(key), latency_limits[service]["threshold_seconds"])
            high_error = exceeds(errors.get(key), errors_limits[service]["threshold"])
            for name, alarm in zip(heads, (high_latency, high_error, combine_decisions([high_latency, high_error]))):
                heads[name].append({"service": service, "alarm": alarm})
        for name, rows in {"r2": group, **heads}.items():
            decisions[sid][name].append({"phase": phase, "alarm": system_decision(rows, services)})
    metrics = {}
    for name in ("r2", "p95", "error", "p95_or_error"):
        per_session = {sid: session_summary(rows[name]) for sid, rows in decisions.items()}
        aggregate = session_summary([w for rows in decisions.values() for w in rows[name]])
        metrics[name] = {**{k: v for k, v in aggregate.items() if not k.endswith("event_detected")},
                         "events_detected": sum(r["event_detected"] for r in per_session.values()),
                         "clean_events": sum(r["clean_event_detected"] for r in per_session.values()),
                         "sessions": {sid: {**conditions[sid], **r} for sid, r in per_session.items()}}
    return metrics


def main():
    model = r2.verify_bundle(BUNDLE)
    require(model["mode"] == "joint", "Wrong reference model")
    inputs.verify_inputs(inputs.DEFAULT_INPUTS)
    cpu_data = inputs.COLLECTIONS / CPU
    cpu_eval = r2.MODELS / (CPU + "-evaluation")
    follow_data = inputs.COLLECTIONS / FOLLOWUP
    follow_eval = r2.MODELS / (FOLLOWUP + "-evaluation")
    pilot_eval = r2.MODELS / "20261103-r2-matched-two-pair-diagnostic"
    pilot_record = inputs.verify_files(pilot_eval, "bank-matched-r2-two-pair-diagnostic/1.0", "completed")
    pilot_data = inputs.confined(pilot_record["dataset"], inputs.COLLECTIONS)
    verify_followup(follow_eval)
    cpu_record = inputs.verify_files(cpu_eval, SCHEMA, "completed")
    require(cpu_record["model_manifest_sha256"] == file_hash(BUNDLE / "manifest.json"), "CPU model differs")
    for dataset, digest in ((cpu_data, cpu_record["processing_sha256"]), (pilot_data, pilot_record["processing_sha256"])):
        verify_processed(dataset)
        require(file_hash(dataset / "processing.json") == digest, "Evaluation dataset differs")
    services = read(cpu_data / "features/manifest.json")["policy"]["bank_services"]
    latency, errors = upper_p95(services), error_limits(services)
    sources = (("cpu", cpu_data, cpu_eval), ("followup", follow_data, follow_eval), ("pilot", pilot_data, pilot_eval))
    results = {name: compare(data, evaluation, services, latency, errors,
                             read(evaluation / "metrics.json") if name == "cpu" else None)
               for name, data, evaluation in sources}
    require(results["cpu"]["r2"]["true_positive"] == 58 and results["cpu"]["p95"]["false_positive"] == 11
            and results["followup"]["r2"]["true_positive"] == 9 and results["pilot"]["r2"]["true_positive"] == 6,
            "Published comparison changed")
    bindings = [BUNDLE / "manifest.json", inputs.DEFAULT_INPUTS / "manifest.json", Path(__file__)]
    for _, data, evaluation in sources:
        bindings.extend((data / "processing.json", evaluation / "manifest.json"))
    atomic_json(HERE / "results.json", {"scope": "development", "final_blind_test": False,
        "inputs_sha256": {p.relative_to(REPO.parent).as_posix(): file_hash(p) for p in bindings},
        "latency_limits": latency, "error_limits": errors, "results": results})
    for name, methods in results.items():
        for method, r in methods.items():
            print(name, method, "events", r["events_detected"], "TP", r["true_positive"],
                  "FP", r["false_positive"], "negatives", r["negative_windows"],
                  "unknown+", r["abstained_positive"], "unknown-", r["abstained_negative"])


if __name__ == "__main__":
    main()
