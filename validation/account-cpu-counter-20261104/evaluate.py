"""Evaluate the two independent diagnostic channels on the accepted counter pilot."""

from collections import Counter, defaultdict
from math import isclose
from pathlib import Path
from statistics import median
import sys

HERE = Path(__file__).resolve().parent
TRACE = HERE.parent / "trace-guards-20261104"
sys.path.insert(0, str(TRACE))

from compare import (BUNDLE, METHOD, SCHEMA, exceeds, inputs, jsonl, r2, read, require, trace_errors,
                     trace_p95, verify_processed)
from experiments import cpu_counter_pilot as counter, cpu_study
from experiments.protocol import REPO, atomic_json
from ml_models.evaluation import counts, system_decision
from ml_models.v2_detectors import combine_decisions

PILOT = "20261104T103614Z-cpu-counter-pilot-5c342249"


def consecutive(previous, current):
    if previous is False or current is False:
        return False
    return True if previous is True and current is True else None


def pressure_source(rows):
    if any(r["pressure"] is None for r in rows):
        return None
    positive = [r for r in rows if r["pressure"] is True]
    if not positive:
        return None
    best = max(r["throttled_seconds_per_second"] for r in positive)
    tied = [r["service"] for r in positive if isclose(r["throttled_seconds_per_second"], best, rel_tol=1e-12, abs_tol=1e-12)]
    return tied[0] if len(tied) == 1 else None


def score_session(sid, rows, services, traces, predictions, trace_policy):
    latency, errors = traces
    groups = defaultdict(list)
    for row in rows:
        groups[row["window_index"]].append(row)
    previous = dict.fromkeys(services)
    windows = []
    for wi, group in sorted(groups.items()):
        require(wi == len(windows) and {r["service"] for r in group} == set(services)
                and len(group) == len(services), "Counter window inventory differs")
        scored = []
        for r in group:
            service = r["service"]
            key = (sid, service, wi, r["asof_unix_ns"])
            duration = r["throttled_seconds_per_second"]
            current = exceeds(duration, 0.0)
            p95_alarm = exceeds(latency.get(key), trace_policy["latency_limits"][service]["threshold_seconds"])
            error_alarm = exceeds(errors.get(key), trace_policy["error_limits"][service]["threshold"])
            scored.append({**r, "r2": predictions[key]["alarm"], "application": combine_decisions([p95_alarm, error_alarm]),
                           "pressure_sample": current, "pressure": consecutive(previous[service], current)})
            previous[service] = current
        signals = {name: system_decision([{"service": r["service"], "alarm": r[name]} for r in scored], services)
                   for name in ("r2", "application", "pressure_sample", "pressure")}
        windows.append({"window_index": wi, "asof_unix_ns": scored[0]["asof_unix_ns"],
                        "signals": signals, "pressure_source": pressure_source(scored)})
    return windows


def evaluate_session(windows, reference, actual_start):
    phases = {w["window_index"]: w for w in reference["windows"]}
    require(len(windows) == len(phases) and all(
        w["asof_unix_ns"] == phases[w["window_index"]]["asof_unix_ns"]
        and w["signals"]["r2"] == phases[w["window_index"]]["alarm"] for w in windows), "R2 window alignment differs")
    for w in windows:
        w["phase"] = phases[w["window_index"]]["phase"]
    summary = {}
    for name in windows[0]["signals"]:
        details = [{**w, "alarm": w["signals"][name]} for w in windows]
        hit = next((w for w in details if w["phase"] == "injection_overlap" and w["alarm"] is True), None)
        first = next((w for w in details if w["alarm"] is True), None)
        summary[name] = {**counts(details), "event_detected": hit is not None,
                         "first_full_window_delay_seconds": (hit["asof_unix_ns"] - actual_start) / counter.NS if hit else None,
                         "first_signal_phase": first["phase"] if first else None}
        if name == "pressure":
            summary[name]["source_at_first_full_window"] = hit["pressure_source"] if hit else None
    return summary


def main():
    path = cpu_study.STUDIES / PILOT
    dataset = inputs.COLLECTIONS / PILOT
    evaluation = r2.MODELS / (PILOT + "-evaluation")
    raw_check = cpu_study.verify(path)
    require(raw_check["status"] == "completed" and raw_check["accepted"] == 4, "Counter pilot incomplete")
    verify_processed(dataset)
    record = inputs.verify_files(evaluation, SCHEMA, "completed")
    r2.verify_bundle(BUNDLE)
    bound = {"collection_sha256": path / "collection.json", "processing_sha256": dataset / "processing.json",
             "model_manifest_sha256": BUNDLE / "manifest.json"}
    require(all(cpu_study.file_hash(p) == record[k] for k, p in bound.items()), "Counter evaluation provenance differs")
    trace_policy = read(TRACE / "results.json")
    inputs.verify_bindings(trace_policy["inputs_sha256"])
    metrics = read(evaluation / "metrics.json")
    refs = {d["ordinal"]: d for d in metrics["sessions"]}
    state = read(path / "collection.json")
    saved_review = read(path / "counter-review.json")["sessions"]
    saved_by_ordinal = {d["ordinal"]: d for d in saved_review}
    services = read(dataset / "features/manifest.json")["policy"]["bank_services"]
    predictions = {inputs.identity(r): r for r in jsonl(evaluation / "predictions.jsonl") if r["method"] == METHOD}
    traces = trace_p95(dataset), trace_errors(dataset / "features", services, {r["session_id"] for r in predictions.values()})
    report, total_points, read_errors = [], 0, 0
    bindings = [path / "study.json", path / "counter-review.json", *bound.values(),
                evaluation / "manifest.json", TRACE / "results.json", Path(__file__)]
    for item in state["sessions"]:
        ordinal = item["ordinal"]
        run = Path(item["run_path"])
        manifest = read(run / "manifest.json")
        sid = "bank:" + manifest["run_id"]
        rows, issues = counter.read_windows(run, manifest)
        ref = refs[ordinal]
        stored = saved_by_ordinal[ordinal]
        phases = {w["window_index"]: w["phase"] for w in ref["windows"]}
        require(not issues and sid == ref["session"] and stored["counter_audit"] == item["audit"]["counter_observer"]
                and stored["windows"] == [{**r, "phase": phases[r["window_index"]]} for r in rows],
                "Counter review differs from archived samples")
        raw = jsonl(run / counter.SAMPLES)
        total_points += len(raw)
        read_errors += sum("error" in r for r in raw)
        scored = score_session(sid, rows, services, traces, predictions, trace_policy)
        treatment = item["condition"] == "treatment"
        start = read(run / "labels/fault-receipt.json")["active"]["observed_unix_ns"] if treatment else None
        summary = evaluate_session(scored, ref, start)
        target_rows = [r for r in rows if treatment and r["service"] == item["case"]["target"]
                       and phases[r["window_index"]] == "injection_overlap"]
        report.append({"ordinal": ordinal, "pair_id": item["pair_id"], "condition": item["condition"], "scores": summary,
                       "target": item["case"]["target"] if treatment else None, "windows": scored,
                       "target_pressure_during_exposure": [r["throttled_seconds_per_second"] for r in target_rows]})
        bindings.extend((run / "seal.json", run / counter.SAMPLES))

    aggregate = {}
    for name in report[0]["scores"]:
        stats = [r["scores"][name] for r in report]
        keys = ("positive_windows", "negative_windows", "true_positive", "false_positive", "abstained_positive", "abstained_negative")
        aggregate[name] = {k: sum(r[k] for r in stats) for k in keys}
        aggregate[name]["events_detected"] = sum(r["event_detected"] for r in stats)
    pressure = [r["scores"]["pressure"] for r in report if r["condition"] == "treatment"]
    aggregate["pressure"]["correct_first_sources"] = sum(
        r["scores"]["pressure"]["source_at_first_full_window"] == r["target"]
        for r in report if r["condition"] == "treatment")
    aggregate["pressure"]["median_first_full_window_delay_seconds"] = median(
        r["first_full_window_delay_seconds"] for r in pressure if r["event_detected"]) if any(r["event_detected"] for r in pressure) else None
    requests = sum((Counter(r["audit"]["all_http_status_counts"]) for r in state["sessions"]), Counter())
    atomic_json(HERE / "results.json", {"study": PILOT, "scope": "development_only",
        "policy": {"application": "Stage 27 fixed p95 or error guard",
                   "resource_pressure": "positive throttled seconds per second in two consecutive windows for the same service",
                   "source": "largest observed throttling rate among persistent services, require complete decisions and unique best score"},
        "inputs_sha256": {p.relative_to(REPO.parent).as_posix(): cpu_study.file_hash(p) for p in bindings},
        "requests": dict(requests), "counter_points": total_points, "counter_read_errors": read_errors,
        "counter_windows": sum(sum(r["audit"]["counter_observer"]["usable_windows"].values()) for r in state["sessions"]),
        "paired_request_contrasts": metrics["paired_request_contrasts"], "aggregate": aggregate, "sessions": report})
    print(aggregate)


if __name__ == "__main__":
    main()
