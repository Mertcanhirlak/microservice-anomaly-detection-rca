"""Freeze Day 1 quota diagnostics and evaluate an independently collected Day 2."""

import argparse
from collections import Counter, defaultdict
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "nominal-cpu-pilot-20261104"))
from review_nominal import (BUNDLE, DURATION, METHOD, SCHEMA, TRACE, REPO, atomic_json, counter, cpu_study,
                            exceeds, inputs, jsonl, persistent_scores, r2, read, require, score_session,
                            system_decision, trace_errors, trace_p95, verify_processed)

DAY1 = "20261104T143233Z-healthy-quota-continuation-e90fe1b7"
CONTRACT = HERE / "day1-calibration.json"
SEAL = HERE / "day1-calibration-seal.json"


def load_package(path, expected_day):
    path = cpu_study.plan_path(path)
    verified = cpu_study.verify(path)
    plan, spec = cpu_study.verify_plan(path)
    require(verified["status"] == "completed" and verified["accepted"] == 12
            and spec["healthy_quota_day"] == expected_day, "Complete healthy quota day required")
    dataset = inputs.COLLECTIONS / path.name
    evaluation = r2.MODELS / (path.name + "-evaluation")
    verify_processed(dataset)
    record = inputs.verify_files(evaluation, SCHEMA, "completed")
    bindings = {"collection_sha256": path / "collection.json", "processing_sha256": dataset / "processing.json",
                "model_manifest_sha256": BUNDLE / "manifest.json"}
    require(all(cpu_study.file_hash(p) == record[k] for k, p in bindings.items()), "Evaluation binding differs")
    policy = read(TRACE / "results.json")
    inputs.verify_bindings(policy["inputs_sha256"])
    services = read(dataset / "features/manifest.json")["policy"]["bank_services"]
    saved = {r["ordinal"]: r for r in read(path / "counter-review.json")["sessions"]}
    state = read(path / "collection.json")
    predictions = {inputs.identity(r): r for r in jsonl(evaluation / "predictions.jsonl") if r["method"] == METHOD}
    traces = trace_p95(dataset), trace_errors(dataset / "features", services, {r["session_id"] for r in predictions.values()})
    bindings = [*bindings.values(), path / "study.json", path / "counter-review.json", evaluation / "manifest.json",
                TRACE / "results.json", Path(__file__),
                HERE.parent / "nominal-cpu-pilot-20261104/review_nominal.py",
                HERE.parent / "account-cpu-counter-20261104/evaluate.py",
                HERE.parent / "cpu-study-review-20261104/review.py",
                REPO / "experiments/cpu_counter_pilot.py", REPO / "ml_models/evaluation.py"]
    captures = []
    for item in state["sessions"]:
        run = Path(item["run_path"])
        manifest = read(run / "manifest.json")
        rows, issues = counter.read_windows(run, manifest)
        sid = "bank:" + manifest["run_id"]
        previous = saved[item["ordinal"]]
        require(not issues and previous["session_id"] == sid and previous["counter_audit"] == item["audit"]["counter_observer"]
                and previous["windows"] == [{**r, "phase": "healthy_control"} for r in rows], "Counter summary differs")
        screen = item["audit"]["control_latency"]
        context = (item["case"]["target"], item["profile"], item["warmup_seconds"])
        windows = score_session(sid, rows, services, traces, predictions, policy)
        raw = jsonl(run / counter.SAMPLES)
        captures.append({"ordinal": item["ordinal"], "cell": context, "screen": screen, "rows": rows, "windows": windows,
                         "requests": item["audit"]["observed_requests"], "sample_points": len(raw),
                         "read_errors": sum("error" in r for r in raw)})
        bindings.extend((run / "seal.json", run / counter.SAMPLES))
    return plan, services, captures, {p.relative_to(REPO.parent).as_posix(): cpu_study.file_hash(p) for p in bindings}


def period(index):
    return "first_minute" if index < 6 else "after_first_minute"


def scores_in_context(rows):
    for context in ("first_minute", "after_first_minute"):
        for row, score in persistent_scores(r for r in rows if period(r["window_index"]) == context):
            yield row, score, context


def fit(captures, services):
    usable = [s for s in captures if s["screen"]["within_review_limit"]]
    limits = defaultdict(list)
    for capture in usable:
        for row, score, context in scores_in_context(capture["rows"]):
            if score is not None:
                limits[row["service"], context].append(score)
    require(len(limits) == 2 * len(services), "Healthy calibration context missing")
    return usable, {s: {ctx: {"threshold_seconds_per_second": max(limits[s, ctx]), "observed": len(limits[s, ctx])}
                        for ctx in ("first_minute", "after_first_minute")} for s in services}


def summarize(captures, services, thresholds, supported):
    summaries = []
    for capture in captures:
        pressure = defaultdict(list)
        for row, score, context in scores_in_context(capture["rows"]):
            s = row["service"]
            value = exceeds(score, thresholds[s][context]["threshold_seconds_per_second"])
            pressure[row["window_index"]].append({"service": s, "alarm": value})
        counts = defaultdict(Counter)
        for window in capture["windows"]:
            wi = window["window_index"]
            signals = {"r2": window["signals"]["r2"], "application": window["signals"]["application"],
                       "calibrated_pressure": system_decision(pressure[wi], services)}
            for name, signal in signals.items():
                outcome = "alarm" if signal is True else "clear" if signal is False else "unknown"
                counts[f"{name}/{period(wi)}"][outcome] += 1
        summaries.append({k: capture[k] for k in ("ordinal", "cell", "screen", "requests", "sample_points", "read_errors")}
                         | {"calibration_cell_supported": tuple(capture["cell"]) in supported, "counts": counts})
    return summaries


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--validation-study", type=Path)
    args = parser.parse_args()
    if args.validation_study is None:
        _, services, captures, bindings = load_package(cpu_study.STUDIES / DAY1, 1)
        usable, limits = fit(captures, services)
        supported = {c["cell"] for c in usable}
        result = {"scope": "development; thresholds fixed before Day 2", "calibration_study": DAY1,
                  "calibration_collection_sha256": bindings[next(k for k in bindings if k.endswith("/collection.json"))],
                  "method": "per-service maximum of two-consecutive-window minimum throttling rates, reset at measurement start and at 60 s",
                  "fixed_application_policy": "stage 27 p95 or trace error",
                  "inputs_sha256": bindings, "selected_ordinals": [c["ordinal"] for c in usable],
                  "review_ordinals": [c["ordinal"] for c in captures if c not in usable],
                  "unsupported_cells": sorted({c["cell"] for c in captures} - supported),
                  "supported_cells": sorted(supported), "thresholds": limits,
                  "day1_descriptive": summarize(captures, services, limits, supported)}
        if CONTRACT.exists():
            require(cpu_study.digest(read(CONTRACT)) == cpu_study.digest(result), "Frozen calibration already exists and differs")
        else:
            atomic_json(CONTRACT, result)
        atomic_json(SEAL, {"calibration_sha256": cpu_study.file_hash(CONTRACT)})
        print(CONTRACT)
    else:
        frozen = read(CONTRACT)
        require(read(SEAL)["calibration_sha256"] == cpu_study.file_hash(CONTRACT), "Day 1 calibration seal differs")
        inputs.verify_bindings(frozen["inputs_sha256"])
        plan, services, captures, bindings = load_package(args.validation_study, 2)
        proof = plan["healthy_evidence"]["calibration"]
        require(Path(proof["path"]).name == DAY1
                and proof["sha256"]["collection.json"] == frozen["calibration_collection_sha256"], "Day 2 refers to another calibration day")
        summary = summarize(captures, services, frozen["thresholds"], {tuple(c) for c in frozen["supported_cells"]})
        output = HERE / (args.validation_study.name + "-results.json")
        atomic_json(output, {"validation_study": args.validation_study.name, "inputs_sha256": bindings,
                             "calibration_sha256": cpu_study.file_hash(CONTRACT), "sessions": summary})
        print(output)


if __name__ == "__main__":
    main()
