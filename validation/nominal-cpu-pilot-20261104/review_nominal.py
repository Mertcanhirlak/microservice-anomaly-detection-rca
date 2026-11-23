"""Verify the nominal CPU continuation and compare fixed diagnostic rules."""

from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "account-cpu-counter-20261104"))
from evaluate import (BUNDLE, METHOD, SCHEMA, TRACE, REPO, atomic_json, counter, cpu_study, evaluate_session,
                      exceeds, inputs, jsonl, pressure_source, r2, read, require, score_session,
                      system_decision, trace_errors, trace_p95, verify_processed)

STUDY = "20261104T120209Z-cpu-continuation-525d1680"
DURATION = "throttled_seconds_per_second"


def persistent_scores(rows):
    previous = {}
    for r in rows:
        service = r["service"]
        current = r[DURATION]
        before = previous.get(service)
        value = min(before, current) if before is not None and current is not None else None
        # A known zero already proves that this two-window minimum cannot exceed a nonnegative threshold.
        if before == 0 or current == 0:
            value = 0.0
        previous[service] = current
        yield r, value


def thresholds(controls, services):
    observed = defaultdict(list)
    for session in controls:
        for row, value in persistent_scores(session["rows"]):
            if value is not None:
                observed[row["service"]].append(value)
    require(set(observed) == set(services), "Missing healthy CPU calibration")
    return {s: {"limit": max(observed[s]), "windows": len(observed[s])} for s in sorted(services)}


def apply_thresholds(scored, rows, services, limits):
    grouped = defaultdict(list)
    for row, value in persistent_scores(rows):
        alarm = exceeds(value, limits[row["service"]]["limit"])
        grouped[row["window_index"]].append({**row, "alarm": alarm, "pressure": alarm})
    for window in scored:
        group = grouped[window["window_index"]]
        window["signals"]["calibrated_pressure"] = system_decision(group, services)
        window["calibrated_source"] = pressure_source(group)


def descriptive_pairs(captures):
    by_pair = defaultdict(dict)
    for item in captures:
        by_pair[item["pair_id"]][item["condition"]] = item
    pairs = []
    for pid, group in by_pair.items():
        control, treatment = group["control"], group["treatment"]
        target = treatment["target"]
        exposed = {w["window_index"] for w in treatment["reference"]["windows"] if w["phase"] == "injection_overlap"}
        pair = {"pair_id": pid, "target": target, "repetition": treatment["repetition"]}
        for name, item in group.items():
            sample = [r for r in item["rows"] if r["service"] == target and r["window_index"] in exposed]
            values = [r[DURATION] for r in sample if r[DURATION] is not None]
            periods = [r["throttled_period_fraction"] for r in sample if r["throttled_period_fraction"] is not None]
            pair[name] = {"observed": len(values), "min_ms_per_s": min(values) * 1000,
                          "max_ms_per_s": max(values) * 1000, "median_ms_per_s": median(values) * 1000,
                          "median_throttled_period_fraction": median(periods) if periods else None}
        pairs.append(pair)
    return pairs


def aggregate(sessions):
    keys = ("positive_windows", "negative_windows", "true_positive", "false_positive", "abstained_positive", "abstained_negative")
    metrics = {}
    for name in sessions[0]["scores"]:
        stats = [r["scores"][name] for r in sessions]
        metrics[name] = {key: sum(x[key] for x in stats) for key in keys}
        metrics[name]["events_detected"] = sum(x["event_detected"] for x in stats)
        if name in {"pressure", "calibrated_pressure"}:
            metrics[name]["correct_first_sources"] = sum(r["scores"][name]["source_at_first_full_window"] == r["target"]
                for r in sessions if r["condition"] == "treatment")
    return metrics


def main():
    path = cpu_study.STUDIES / STUDY
    data = inputs.COLLECTIONS / STUDY
    evaluation = r2.MODELS / (STUDY + "-evaluation")
    audited = cpu_study.verify(path)
    require(audited["status"] == "completed" and audited["accepted"] == 8, "Nominal pilot incomplete")
    verify_processed(data)
    record = inputs.verify_files(evaluation, SCHEMA, "completed")
    r2.verify_bundle(BUNDLE)
    artifacts = {"collection_sha256": path / "collection.json", "processing_sha256": data / "processing.json",
                 "model_manifest_sha256": BUNDLE / "manifest.json"}
    require(all(cpu_study.file_hash(p) == record[k] for k, p in artifacts.items()), "Evaluation binding differs")
    trace_policy = read(TRACE / "results.json")
    inputs.verify_bindings(trace_policy["inputs_sha256"])
    references = {r["ordinal"]: r for r in read(evaluation / "metrics.json")["sessions"]}
    saved = {r["ordinal"]: r for r in read(path / "counter-review.json")["sessions"]}
    state = read(path / "collection.json")
    predictions = {inputs.identity(r): r for r in jsonl(evaluation / "predictions.jsonl") if r["method"] == METHOD}
    services = read(data / "features/manifest.json")["policy"]["bank_services"]
    traces = trace_p95(data), trace_errors(data / "features", services, {r["session_id"] for r in predictions.values()})
    captures, points, errors = [], 0, 0
    bindings = [path / "study.json", path / "counter-review.json", *artifacts.values(), evaluation / "manifest.json",
                TRACE / "results.json", Path(__file__)]
    for item in state["sessions"]:
        ordinal = item["ordinal"]
        run = Path(item["run_path"])
        manifest = read(run / "manifest.json")
        sid = "bank:" + manifest["run_id"]
        reference = references[ordinal]
        rows, issues = counter.read_windows(run, manifest)
        phases = {w["window_index"]: w["phase"] for w in reference["windows"]}
        require(not issues and reference["session"] == sid and saved[ordinal]["counter_audit"] == item["audit"]["counter_observer"]
                and saved[ordinal]["windows"] == [{**r, "phase": phases[r["window_index"]]} for r in rows],
                "Saved counter summary differs from its archive")
        raw = jsonl(run / counter.SAMPLES)
        points += len(raw)
        errors += sum("error" in r for r in raw)
        start = read(run / "labels/fault-receipt.json")["active"]["observed_unix_ns"] if item["condition"] == "treatment" else None
        captures.append({"ordinal": ordinal, "pair_id": item["pair_id"], "condition": item["condition"],
                         "repetition": item["repetition"], "target": item["case"]["target"], "session": sid,
                         "rows": rows, "reference": reference, "actual_start": start})
        bindings.extend((run / "seal.json", run / counter.SAMPLES))
    controls = [r for r in captures if r["condition"] == "control" and r["repetition"] == 1]
    require(len(controls) == 2 and len({r["target"] for r in controls}) == 2, "Steady calibration selection differs")
    limits = thresholds(controls, services)

    sessions = []
    for item in captures:
        rows = item["rows"]
        scored = score_session(item["session"], rows, services, traces, predictions, trace_policy)
        apply_thresholds(scored, rows, services, limits)
        scores = evaluate_session(scored, item["reference"], item["actual_start"])
        first = next((w for w in scored if w["phase"] == "injection_overlap" and w["signals"]["calibrated_pressure"] is True), None)
        scores["calibrated_pressure"]["source_at_first_full_window"] = first["calibrated_source"] if first else None
        sessions.append({k: item[k] for k in ("ordinal", "pair_id", "condition", "target", "repetition")}
                        | {"scores": scores, "windows": scored})

    summary = {"all_descriptive": aggregate(sessions), "held_out_variable": aggregate([r for r in sessions if r["repetition"] == 2])}
    request_status = sum((Counter(r["audit"]["all_http_status_counts"]) for r in state["sessions"]), Counter())
    result = {"scope": "exploratory development", "study": STUDY,
              "inputs_sha256": {p.relative_to(REPO.parent).as_posix(): cpu_study.file_hash(p) for p in bindings},
              "http_status": dict(request_status), "counter_points": points, "counter_read_errors": errors,
              "counter_windows": sum(sum(x["audit"]["counter_observer"]["usable_windows"].values()) for x in state["sessions"]),
              "policy": "Each service uses the maximum two-window minimum throttled duration rate in the two steady healthy controls. Variable pairs are excluded from calibration.",
              "calibration_ordinals": [r["ordinal"] for r in controls], "thresholds": limits,
              "matched_counter_contrasts": descriptive_pairs(captures),
              "matched_client_contrasts": read(evaluation / "metrics.json")["paired_request_contrasts"],
              "summary": summary, "sessions": sessions}
    atomic_json(HERE / "results.json", result)
    print(summary)


if __name__ == "__main__":
    main()
