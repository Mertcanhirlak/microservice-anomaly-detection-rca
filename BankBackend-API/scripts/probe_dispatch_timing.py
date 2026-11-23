"""Measure dispatch and worker delay with the existing admission rule on local health reads."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.protocol import atomic_json, dispatch_allowed, percentile
from ml_live.validation import hashed, require


NS = 1_000_000_000
LIMIT_NS = 250_000_000
MAX_WORKERS = 32
URL = "http://127.0.0.1:18081/health"


def timing(scheduled_ns, enqueued_ns, worker_started_ns):
    require(scheduled_ns <= enqueued_ns <= worker_started_ns, "Unexpected dispatch clock ordering")
    return {"scheduled_ns": scheduled_ns, "enqueued_ns": enqueued_ns, "worker_started_ns": worker_started_ns,
            "before_enqueue_ns": enqueued_ns - scheduled_ns, "worker_wait_ns": worker_started_ns - enqueued_ns,
            "total_dispatch_ns": worker_started_ns - scheduled_ns}


def compare_clock():
    synthetic = timing(1_000, 1_500, 2_250)
    require([synthetic[x] for x in ("before_enqueue_ns", "worker_wait_ns", "total_dispatch_ns")] == [500, 750, 1250],
            "The clock components did not reproduce the synthetic observation")
    allowed, reason = dispatch_allowed(LIMIT_NS + 1, 0, 0, MAX_WORKERS, LIMIT_NS)
    require(not allowed and reason == "dispatch_lag", "Late admission was not rejected")
    allowed, reason = dispatch_allowed(1, 0, MAX_WORKERS, MAX_WORKERS, LIMIT_NS)
    require(not allowed and reason == "in_flight_limit", "Busy admission was not rejected")
    return {"before_enqueue_ns": 500, "worker_wait_ns": 750, "total_dispatch_ns": 1250,
            "checked_drop_reasons": ["dispatch_lag", "in_flight_limit"]}


def work(sequence, scheduled, enqueued):
    started = time.perf_counter_ns()
    try:
        with build_opener(ProxyHandler({})).open(URL, timeout=4) as response:
            status, error = response.status, None
    except (URLError, OSError) as problem:
        status, error = getattr(problem, "code", None), type(problem).__name__
    return {"seq": sequence, **timing(scheduled, enqueued, started), "finished_ns": time.perf_counter_ns(),
            "outcome": "http" if error is None else "request_error", "http_status": status, "error": error}


def collect(rate, seconds):
    rows, pending = [], set()
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as workers:
        anchor = time.perf_counter_ns()
        for sequence in range(seconds * rate):
            scheduled = anchor + sequence * NS // rate
            remaining = scheduled - time.perf_counter_ns()
            while remaining > 0:
                time.sleep(min(.05, remaining / NS))
                remaining = scheduled - time.perf_counter_ns()
            done = {future for future in pending if future.done()}
            rows.extend(future.result() for future in done)
            pending.difference_update(done)
            admitted = time.perf_counter_ns()
            allowed, reason = dispatch_allowed(admitted, scheduled, len(pending), MAX_WORKERS, LIMIT_NS)
            if not allowed:
                rows.append({"seq": sequence, "scheduled_ns": scheduled, "admission_checked_ns": admitted,
                             "before_enqueue_ns": admitted - scheduled, "outcome": "generator_drop", "reason": reason})
                continue
            enqueued = time.perf_counter_ns()
            pending.add(workers.submit(work, sequence, scheduled, enqueued))
        rows.extend(future.result() for future in pending)
    rows.sort(key=lambda row: row["seq"])
    require([row["seq"] for row in rows] == list(range(seconds * rate)), "Timing inventory differs")
    made = [row for row in rows if row["outcome"] != "generator_drop"]
    for row in made:
        require(row["before_enqueue_ns"] + row["worker_wait_ns"] == row["total_dispatch_ns"], "Timing breakdown differs")
    def stats(field):
        values = [row[field] / 1e6 for row in made]
        return {"p95": percentile(values, .95), "max": max(values)} if values else {"p95": None, "max": None}
    return {"rate": rate, "seconds": seconds, "attempts": len(rows), "http_200": sum(row.get("http_status") == 200 for row in rows),
            "drops_before_enqueue": len(rows) - len(made), "worker_starts_after_limit": sum(row["total_dispatch_ns"] > LIMIT_NS for row in made),
            "before_enqueue_ms": stats("before_enqueue_ns"), "worker_wait_ms": stats("worker_wait_ns"),
            "total_dispatch_ms": stats("total_dispatch_ns"), "rows": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds-per-profile", type=int, default=180)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    seal = args.output.with_name(args.output.stem + "-seal.json")
    require(30 <= args.seconds_per_profile <= 300 and not args.output.exists() and not seal.exists(), "Use 30..300 seconds and a new output")
    with build_opener(ProxyHandler({})).open(URL, timeout=4) as response:
        require(response.status == 200, "Local Gateway is not healthy")
    checks = compare_clock()
    results = [collect(rate, args.seconds_per_profile) for rate in (8, 10)]
    atomic_json(args.output, {"scope": "local development HTTP health probe with the canonical admission predicate",
                             "implementation_sha256": hashed(Path(__file__)), "clock_checks": checks, "profiles": results})
    atomic_json(seal, {"evaluation_sha256": hashed(args.output)})
    print(json.dumps({"output": str(args.output), "sha256": hashed(args.output),
                      "profiles": [{k: v for k, v in row.items() if k != "rows"} for row in results]}))
