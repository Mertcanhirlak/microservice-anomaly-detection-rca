"""Read-only, all-service Docker CPU telemetry for the matched counter pilot."""

from collections import defaultdict
from pathlib import Path
import json
import os
import subprocess
import sys
import time

from experiments.cpu_quota import COMPOSE, CpuLease, CpuRunner, command, docker_get, parent_process
from experiments.protocol import REPO, SERVICES, atomic_json

NS = 1_000_000_000
STEP_SECONDS = 2
WINDOW_SECONDS = 10
MAX_READ_NS = NS
COUNTERS = ("periods", "throttled_periods", "throttled_time")
SAMPLES = "raw/cpu-counter-samples.jsonl"
STATUS = "raw/cpu-counter-status.json"
OWNER = "labels/cpu-counter-observer-owner.json"


def containers():
    ids = command(*COMPOSE, "ps", "-q", *sorted(SERVICES)).splitlines()
    inspected = json.loads(command("docker", "inspect", *ids)) if ids else []
    result = {row["Config"]["Labels"]["com.docker.compose.service"]: row["Id"] for row in inspected
              if row["State"]["Running"]}
    if set(result) != SERVICES or len(inspected) != len(SERVICES):
        raise ValueError("Expected five running Bank containers for the counter observer")
    if any(len(cid) != 64 or any(c not in "0123456789abcdef" for c in cid) for cid in result.values()):
        raise ValueError("Invalid container IDs for the counter observer")
    return result


def counter_point(item):
    service, identifier = item
    wall, mono = time.time_ns(), time.perf_counter_ns()
    row = {"service": service, "container": identifier, "read_started_unix_ns": wall}
    try:
        path = f"/containers/{identifier}/stats?stream=false&one-shot=true"
        response = docker_get(path)
        stats = response["cpu_stats"]["throttling_data"]
        counters = {key: stats[key] for key in COUNTERS}
        if not all(type(v) is int and v >= 0 for v in counters.values()):
            raise ValueError("Invalid cgroup counter")
        row["counters"] = counters
    except (OSError, KeyError, ValueError) as error:
        row["error"] = type(error).__name__
    row.update(observed_unix_ns=time.time_ns(), read_elapsed_ns=time.perf_counter_ns() - mono)
    return row


def probe():
    rows = [counter_point(item) for item in sorted(containers().items())]
    if any("counters" not in r or r["read_elapsed_ns"] > MAX_READ_NS for r in rows):
        raise ValueError("The observer did not read all five CPU counters within one second")
    return rows


def observe(run, start_ns, seconds, pid):
    run = Path(run)
    endpoints = sorted(containers().items())
    sample_file = run / SAMPLES
    sample_file.parent.mkdir(parents=True, exist_ok=True)
    rounds = 0
    with parent_process(pid) as alive, sample_file.open("x", encoding="utf-8") as stream:
        for offset in range(1, seconds, STEP_SECONDS):
            tick = start_ns + offset * NS
            while alive() and time.perf_counter_ns() < tick:
                time.sleep(max(0, min(.2, (tick - time.perf_counter_ns()) / NS)))
            if not alive():
                return
            if time.perf_counter_ns() - tick >= NS:
                continue
            for item in endpoints:
                row = counter_point(item)
                if not alive():
                    return
                stream.write(json.dumps(row, allow_nan=False) + "\n")
            stream.flush()
            rounds += 1
        os.fsync(stream.fileno())
    atomic_json(run / STATUS, {"completed_rounds": rounds, "services": [s for s, _ in endpoints]})


class CounterLease(CpuLease):
    """Start a separate reader and let the existing lease own quota cleanup."""

    observer = None

    def start(self):
        super().start()
        config = self.manifest["config"]
        start = self.manifest["clock_anchor"]["monotonic_ns"] + config["warmup_seconds"] * NS
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        with (self.directory / "cpu-counter-observer.log").open("xb") as log:
            self.observer = subprocess.Popen(
                [sys.executable, "-B", "-m", "experiments.cpu_counter_pilot",
                 str(self.run), str(start), str(config["duration_seconds"]), str(os.getpid())],
                cwd=REPO, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, creationflags=flags)
        atomic_json(self.run / OWNER, {"pid": self.observer.pid})

    def close(self):
        super().close()
        if self.observer is not None and self.observer.poll() is None:
            finished_traffic = time.time_ns() >= self.manifest["measurement_end_unix_ns"]
            if finished_traffic:
                try:
                    self.observer.wait(timeout=4)
                    return
                except subprocess.TimeoutExpired:
                    pass
            self.observer.kill()
            self.observer.wait(timeout=4)


class CounterRunner(CpuRunner):
    def fault_lease(self):
        return CounterLease(self.manifest)


def feature_rows(samples, start_ns, count):
    groups = defaultdict(list)
    issues = set()
    identities, previous = {}, {}
    for row in samples:
        service, identifier = row["service"], row["container"]
        observed, begin = row["observed_unix_ns"], row["read_started_unix_ns"]
        elapsed = row["read_elapsed_ns"]
        if service not in SERVICES or identities.setdefault(service, identifier) != identifier:
            issues.add("counter_identity_changed")
            continue
        if "counters" not in row or not 0 < elapsed <= MAX_READ_NS:
            continue
        if not begin <= observed or abs(observed - begin - elapsed) > 100_000_000:
            issues.add("counter_clock_mismatch")
            continue
        values = row["counters"]
        if service in previous:
            last, counters = previous[service]
            if observed <= last or any(values[k] < counters[k] for k in COUNTERS):
                issues.add("counter_reset_or_order")
        previous[service] = (observed, values)
        window = (observed - start_ns) // (WINDOW_SECONDS * NS)
        lower = start_ns + window * WINDOW_SECONDS * NS
        if 0 <= window < count and lower <= begin:
            groups[service, window].append(row)

    result = []
    for window in range(count):
        for service in sorted(SERVICES):
            points = groups[service, window]
            span = (points[-1]["observed_unix_ns"] - points[0]["observed_unix_ns"]) / NS if points else 0
            largest_gap = max(((b["observed_unix_ns"] - a["observed_unix_ns"]) / NS
                               for a, b in zip(points, points[1:])), default=0)
            valid = len(points) >= 3 and span >= 5 and largest_gap <= 4.5
            periods = throttled = duration = None
            if valid:
                start, end = points[0]["counters"], points[-1]["counters"]
                periods, throttled, duration = (end[k] - start[k] for k in COUNTERS)
                if not 0 <= throttled <= periods or duration < 0:
                    issues.add("counter_delta_invalid")
                    valid = False
            result.append({"service": service, "window_index": window,
                "asof_unix_ns": start_ns + (window + 1) * WINDOW_SECONDS * NS, "samples": len(points),
                "observed_span_seconds": span,
                "throttled_period_fraction": throttled / periods if valid and periods else None,
                "throttled_seconds_per_second": duration / NS / span if valid else None})
    return result, issues


def read_windows(run, manifest):
    count = manifest["config"]["duration_seconds"] // WINDOW_SECONDS
    status_path = run / STATUS
    if not (run / SAMPLES).is_file() or not status_path.is_file():
        return [], {"counter_observer_incomplete"}
    status = json.loads(status_path.read_bytes())
    samples = [json.loads(line) for line in (run / SAMPLES).read_text(encoding="utf-8").splitlines()]
    rows, issues = feature_rows(samples, manifest["measurement_start_unix_ns"], count)
    if set(status["services"]) != SERVICES or len(samples) != status["completed_rounds"] * len(SERVICES):
        issues.add("counter_sample_inventory")
    return rows, issues


def audit(run, manifest):
    rows, issues = read_windows(run, manifest)
    count = manifest["config"]["duration_seconds"] // WINDOW_SECONDS
    observed = {s: sum(r["service"] == s and r["throttled_seconds_per_second"] is not None for r in rows) for s in sorted(SERVICES)}
    if any(10 * n < 9 * count for n in observed.values()):
        issues.add("counter_coverage_below_90_percent")
    return {"passed": not issues, "errors": sorted(issues), "windows_per_service": count,
            "usable_windows": observed}


def report(path, sessions, evaluation):
    metrics = json.loads((evaluation / "metrics.json").read_bytes())
    phases = {d["ordinal"]: {w["window_index"]: w["phase"] for w in d["windows"]} for d in metrics["sessions"]}
    output = []
    for session in sessions:
        run = Path(session["run_path"])
        manifest = json.loads((run / "manifest.json").read_bytes())
        windows, issues = read_windows(run, manifest)
        if issues or not session["passed"]:
            raise ValueError("Unaccepted CPU counter capture")
        entry = {"ordinal": session["ordinal"], "pair_id": session["pair_id"], "condition": session["condition"],
            "counter_audit": session["audit"]["counter_observer"],
            "windows": [{**r, "phase": phases[session["ordinal"]][r["window_index"]]} for r in windows]}
        if "analysis_role" in session:
            entry.update({k: session[k] for k in ("analysis_role", "profile", "warmup_seconds", "collection_day", "block")})
            entry["session_id"] = "bank:" + manifest["run_id"]
            entry["capped_service"] = session["case"]["target"]
            entry["normal_quota_us"] = session["case"]["nominal_quota_us"]
            entry["latency_review"] = session["audit"]["control_latency"]
            entry["traffic_segments"] = manifest["config"]["traffic"]
        output.append(entry)
    destination = path / "counter-review.json"
    result = {"scope": "development_only", "window_seconds": WINDOW_SECONDS,
              "sample_interval_seconds": STEP_SECONDS, "sessions": output}
    if output and "analysis_role" in output[0]:
        result["healthy_review"] = {
            "analysis_role": output[0]["analysis_role"],
            "within_latency_screen": [r["ordinal"] for r in output if r["latency_review"]["within_review_limit"]],
            "latency_review_required": [r["ordinal"] for r in output if not r["latency_review"]["within_review_limit"]],
            "usable_counter_windows": sum(sum(r["counter_audit"]["usable_windows"].values()) for r in output),
        }
    atomic_json(destination, result)
    return str(destination)


if __name__ == "__main__":
    if sys.argv[1:] == ["--probe"]:
        print(json.dumps(probe()))
    else:
        observe(Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]))
