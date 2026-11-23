"""Summarize monotonic request timings from sealed experiment captures."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.engine import validate
from experiments.protocol import atomic_json, build_plan, digest, percentile
from ml_live.validation import hashed, lines, read, require


SCHEDULE = ("scheduled_ns", "admission_checked_ns")
SENT = ("enqueue_requested_ns", "worker_started_ns", "http_started_ns", "http_finished_ns")
MEASURES = ("schedule_to_admission", "admission_to_enqueue_request", "enqueue_request_to_worker",
            "worker_start_to_http", "http_duration", "schedule_to_worker")


def spans(row, scheduled_ns, limit_ns):
    timing = row.get("dispatch_timing", {})
    dropped = row["outcome"] == "generator_drop"
    expected = SCHEDULE if dropped else (*SCHEDULE, *SENT)
    require(set(timing) == set(expected), "Missing or unexpected monotonic timestamp fields")
    stamps = [timing[key] for key in expected]
    require(all(type(value) is int for value in stamps) and stamps == sorted(stamps)
            and stamps[0] == scheduled_ns, "Monotonic timestamps or scheduled time differ")
    admitted_delay = stamps[1] - scheduled_ns
    result = {"schedule_to_admission": admitted_delay}
    if dropped:
        reason = "dispatch_lag" if admitted_delay > limit_ns else "in_flight_limit"
        require(row["reason"] == reason and row["dispatch_lag_ns"] == admitted_delay, "Drop reason or lag differs")
        return result

    _, admitted, enqueue_requested, worker_started, http_started, http_finished = stamps
    worker_delay = worker_started - scheduled_ns
    require(admitted_delay <= limit_ns and row["dispatch_lag_ns"] == worker_delay,
            "Admitted request violates the registered admission check or its logged lag differs")
    return {**result, "admission_to_enqueue_request": enqueue_requested - admitted,
            "enqueue_request_to_worker": worker_started - enqueue_requested,
            "worker_start_to_http": http_started - worker_started, "http_duration": http_finished - http_started,
            "schedule_to_worker": worker_delay}


def summarize(rows, limit_ns):
    counts = Counter(row["reason"] for row, _ in rows if row["outcome"] == "generator_drop")
    statuses = Counter(str(row["http_status"]) for row, _ in rows if row["outcome"] == "http")
    timing = {}
    for field in MEASURES:
        values = [sample[field] / 1e6 for _, sample in rows if field in sample]
        timing[field] = {"samples": len(values), "p95_ms": percentile(values, .95), "max_ms": max(values, default=None)}
    return {"requests": len(rows), "drops_before_enqueue": dict(counts), "http_status_counts": dict(statuses),
            "transport_errors": sum(row["outcome"] == "transport_error" for row, _ in rows),
            "starts_after_admission_limit": [{"seq": row["seq"], "offset_ns": row["offset_ns"],
                                               "action": row["action"], "elapsed_ns": sample}
                                              for row, sample in rows if sample.get("schedule_to_worker", 0) > limit_ns],
            "timing": timing}


def evaluate_run(run):
    run = Path(run).resolve()
    verified = validate(run)
    manifest = read(run / "manifest.json")
    require(manifest.get("timing_policy", {}).get("dispatch_schema") == "bank-dispatch-timing/1.0",
            "This capture predates monotonic dispatch timing")
    config = manifest["config"]
    planned = build_plan(config)
    require(manifest["planned_request_count"] == len(planned) and manifest["plan_sha256"] == digest(planned),
            "Sealed request plan differs")
    raw = sorted(lines(run / "requests.jsonl"), key=lambda row: row["seq"])
    require(len(raw) == len(planned) and all(all(actual.get(key) == value for key, value in expected.items())
            for expected, actual in zip(planned, raw, strict=True)), "Actual request inventory differs from the sealed plan")
    origin = manifest["clock_anchor"]["monotonic_ns"] + config["warmup_seconds"] * 10**9
    limit_ns = config["max_dispatch_lag_ms"] * 10**6
    rows = [(row, spans(row, origin + row["offset_ns"], limit_ns)) for row in raw]
    measured = [item for item in rows if item[0]["offset_ns"] >= 0]
    return {"run": str(run), "capture_seal_sha256": hashed(run / "seal.json"),
            "workload_mix": config.get("workload_mix"), "traffic": config["traffic"],
            "max_in_flight": config["max_in_flight"], "admission_limit_ms": config["max_dispatch_lag_ms"],
            "quality": verified, "all": summarize(rows, limit_ns), "measurement": summarize(measured, limit_ns),
            "measurement_transfers": summarize([item for item in measured if item[0]["action"] == "transfer"], limit_ns),
            "drops": [{"seq": row["seq"], "offset_ns": row["offset_ns"], "action": row["action"],
                       "reason": row["reason"], "elapsed_ns": sample} for row, sample in rows if row["outcome"] == "generator_drop"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="append", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    seal = args.output.with_name(args.output.stem + "-seal.json")
    require(not args.output.exists() and not seal.exists(), "Choose a fresh output path")
    require(len(set(path.resolve() for path in args.run)) == len(args.run), "Duplicate capture")
    result = {"schema": "bank-dispatch-timing-evaluation/1.0", "implementation_sha256": hashed(Path(__file__)),
              "runs": [evaluate_run(run) for run in args.run]}
    atomic_json(args.output, result)
    atomic_json(seal, {"evaluation_sha256": hashed(args.output)})
    print(json.dumps({"output": str(args.output), "evaluation_sha256": hashed(args.output),
                      "runs": [{"run": row["run"], "quality_passed": row["quality"]["quality_passed"],
                                "requests": row["all"]["requests"], "drops": len(row["drops"]),
                                "transfers": row["measurement_transfers"]["requests"]} for row in result["runs"]]}))
