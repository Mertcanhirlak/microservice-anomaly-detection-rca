"""A bounded Docker CPU quota worker for the local Linux/cgroup-v2 test stack."""

from contextlib import contextmanager
from pathlib import Path
import ctypes
import http.client
import json
import os
import subprocess
import sys
import time
from types import SimpleNamespace

from experiments.engine import Runner, command
from experiments.protocol import LOCK, REPO, RUNS, SERVICES, atomic_json

PERIOD_US = 100_000
TARGETS = {"bank-account", "bank-transfer"}
COMPOSE = ("docker", "compose", "-f", "compose.microservices.yml")
LOCAL_PIPE = r"\\.\pipe\dockerDesktopLinuxEngine"
DOCKER_CONTEXT = "npipe:////./pipe/dockerDesktopLinuxEngine"


def read(path):
    return json.loads(path.read_bytes())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def target_container(target):
    require(target in TARGETS, "Unknown CPU target")
    return service_container(target)


def service_container(target):
    require(target in SERVICES, "Unknown Bank service")
    identifier = command(*COMPOSE, "ps", "-q", target)
    require(len(identifier) == 64 and all(c in "0123456789abcdef" for c in identifier), "Expected one local running target")
    return identifier


def docker_read(path):
    with open(LOCAL_PIPE, "r+b", buffering=0) as pipe:
        request = f"GET /v1.51{path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"
        pipe.write(request.encode("ascii"))
        response = http.client.HTTPResponse(SimpleNamespace(makefile=lambda *_: pipe))
        response.begin()
        require(response.status == 200, f"Local Docker API returned HTTP {response.status}")
        return json.loads(response.read())


def docker_get(path):
    # The observer and transition worker share the local pipe. Bound retries
    # for transient I/O errors while leaving API/schema errors visible.
    for attempt in range(4):
        try:
            return docker_read(path)
        except (OSError, http.client.IncompleteRead):
            if attempt == 3:
                raise
            time.sleep(.04 * (attempt + 1))


def read_engine_counters(identifier):
    require(len(identifier) == 64 and all(c in "0123456789abcdef" for c in identifier), "Invalid local container ID")
    host = docker_get(f"/containers/{identifier}/json")["HostConfig"]
    cpu = docker_get(f"/containers/{identifier}/stats?stream=false&one-shot=true")["cpu_stats"]
    quota, period = host.get("CpuQuota", 0), host.get("CpuPeriod") or PERIOD_US
    counts = cpu["throttling_data"]
    return {"quota": quota if quota > 0 else None, "period": period, "nano_cpus": host.get("NanoCpus", 0), "stats": {
        "nr_periods": counts["periods"], "nr_throttled": counts["throttled_periods"],
        "throttled_usec": counts["throttled_time"] // 1000, "usage_usec": cpu["cpu_usage"]["total_usage"] // 1000},
        "observed_unix_ns": time.time_ns()}


def sample(identifier):
    # Bound a pipe read independently so it cannot keep the quota active indefinitely.
    process = subprocess.run([sys.executable, "-X", "utf8", "-m", "experiments.cpu_quota", "--stats", identifier],
        cwd=REPO, capture_output=True, timeout=3, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    if process.returncode != 0:
        lines = process.stderr.decode("utf-8", errors="replace").splitlines()
        detail = lines[-1] if lines else f"exit {process.returncode}"
        raise ValueError(f"Could not read local Docker CPU counters: {detail}")
    return json.loads(process.stdout)


def unlimited_snapshot(identifier):
    current = sample(identifier)
    require(current["quota"] is None and current["period"] == PERIOD_US and current["nano_cpus"] == 0,
        "CPU target is not at the registered unlimited baseline")
    return current


def baseline(target):
    identifier = target_container(target)
    current = unlimited_snapshot(identifier)
    return identifier, current


def kernel_baseline(target):
    identifier = service_container(target)
    unlimited_snapshot(identifier)
    require(command("docker", "exec", identifier, "cat", "/sys/fs/cgroup/cpu.max") == "max 100000",
        "Kernel CPU quota does not match the restored baseline")


def update_quota(identifier, quota):
    result = subprocess.run(["rtk", "proxy", "docker", "update", f"--cpu-quota={quota}", identifier],
        cwd=REPO, capture_output=True, timeout=6, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    require(result.returncode == 0, "Local Docker refused the CPU quota update")


def restore(journal, quota=None):
    identifier = journal["container"]
    require(target_container(journal["target"]) == identifier, "CPU target container identity changed")
    current = sample(identifier)
    require(current["period"] == PERIOD_US and current.get("nano_cpus", 0) == 0,
        "Unexpected foreign CPU quota; leave it intact")
    if current["quota"] != quota:
        require(current["quota"] in {journal["quota_us"], journal.get("nominal_quota_us", journal["quota_us"])},
            "Unexpected foreign CPU quota; leave it intact")
        update_quota(identifier, quota if quota is not None else -1)
        current = sample(identifier)
    require(current["quota"] == quota and current["period"] == PERIOD_US, "CPU limit was not restored")
    return current


@contextmanager
def parent_process(pid):
    if os.name == "nt":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32)
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
        kernel.WaitForSingleObject.restype = ctypes.c_uint32
        kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
        handle = kernel.OpenProcess(0x00100000, 0, pid)
        require(handle, "CPU worker could not observe the runner process")
        try:
            yield lambda: kernel.WaitForSingleObject(handle, 0) == 258
        finally:
            kernel.CloseHandle(handle)
    else:
        yield lambda: os.getppid() == pid


def worker(run):
    run = Path(run).resolve()
    require(run.is_relative_to(RUNS.resolve()), "CPU worker must use a local run")
    directory = run / "labels"
    schedule = read(directory / "cpu-schedule.json")
    journal_path = directory / "cpu-journal.json"
    result_path = directory / "cpu-observation.json"
    owner = read(LOCK)
    require(Path(owner["run_path"]).resolve() == run and owner["pid"] == schedule["pid"], "CPU worker does not own the active run")
    atomic_json(directory / "cpu-worker-owner.json", {"pid": os.getpid()})
    result = {"status": "running", "target": schedule["target"], "quota_us": schedule["quota_us"]}
    nominal = schedule.get("nominal_quota_us")
    journal = None
    try:
        with parent_process(schedule["pid"]) as alive:
            def wait_until(monotonic_ns):
                while alive() and not (directory / "cpu-cancel.json").exists():
                    remaining = (monotonic_ns - time.perf_counter_ns()) / 1e9
                    if remaining <= 0:
                        return
                    time.sleep(min(0.2, remaining))
                raise InterruptedError("Runner ended before the CPU schedule finished")

            if nominal is not None:
                require(alive() and not (directory / "cpu-cancel.json").exists(), "CPU study was canceled")
                identifier, result["unlimited_before"] = baseline(schedule["target"])
                journal = {"container": identifier, "target": schedule["target"], "quota_us": schedule["quota_us"] or nominal,
                           "nominal_quota_us": nominal, "restored": False}
                atomic_json(journal_path, journal)
                update_quota(identifier, nominal)
                result["nominal_applied"] = sample(identifier)
                require(result["nominal_applied"]["quota"] == nominal
                    and time.perf_counter_ns() <= schedule["nominal_ready_by_monotonic_ns"], "Normal CPU quota missed warmup")

            wait_until(schedule["start_monotonic_ns"] - 5_000_000_000)
            if nominal is None:
                identifier, result["before"] = baseline(schedule["target"])
            else:
                result["before"] = sample(identifier)
                require(result["before"]["quota"] == nominal, "Normal CPU quota changed before the comparison")
            wait_until(schedule["start_monotonic_ns"])
            expected = schedule["quota_us"] if schedule["quota_us"] is not None else nominal
            if schedule["quota_us"] is not None:
                if journal is None:
                    journal = {"container": identifier, "target": schedule["target"], "quota_us": schedule["quota_us"], "restored": False}
                    atomic_json(journal_path, journal)
                result["apply_started_unix_ns"] = time.time_ns()
                update_quota(identifier, expected)
            result["active"] = sample(identifier)
            require(result["active"]["quota"] == expected, "Effective CPU limit differs")
            wait_until(schedule["end_monotonic_ns"] - 3_000_000_000)
            result["late"] = sample(identifier)
            require(result["late"]["quota"] == expected, "CPU limit changed during exposure")
            wait_until(schedule["end_monotonic_ns"])
            if nominal is not None:
                if schedule["quota_us"] is not None:
                    result["release_started_unix_ns"] = time.time_ns()
                    result["restored"] = restore(journal, nominal)
                wait_until(schedule["finish_monotonic_ns"])
                result["nominal_at_finish"] = sample(identifier)
                require(result["nominal_at_finish"]["quota"] == nominal, "Normal CPU quota changed before the capture finished")
            result["status"] = "completed"
    except Exception as error:
        result.update(status="failed", error=str(error))
    finally:
        if journal is not None:
            final_key = "restored" if nominal is None else "unlimited_after"
            if nominal is None:
                result["release_started_unix_ns"] = time.time_ns()
            for attempt in range(3):
                try:
                    restored = restore(journal)
                    atomic_json(journal_path, {**journal, "restored": True, "restored_observation": restored})
                    result[final_key] = restored
                    break
                except Exception as error:
                    result["restore_error"] = str(error)
                    time.sleep(attempt + 1)
            if final_key not in result:
                result["status"] = "failed"
        atomic_json(result_path, result)
    if result["status"] == "completed" and schedule["quota_us"] is not None:
        changes = {k: result["late"]["stats"][k] - result["active"]["stats"][k]
            for k in ("nr_periods", "nr_throttled", "throttled_usec", "usage_usec")}
        atomic_json(directory / "fault-receipt.json", {"leaseId": schedule["lease_id"], "service": schedule["target"],
            "kind": "cpu_quota", "hitCount": changes["nr_throttled"], "throttling_delta": changes, **result})
    return result["status"] == "completed"


class CpuLease:
    def __init__(self, manifest):
        self.manifest = manifest
        self.run = Path(manifest["run_path"])
        self.directory = self.run / "labels"
        self.process = None
        self.closed = False
        self.finish_monotonic_ns = None

    def start(self):
        config = self.manifest["config"]
        fault = config["fault"]
        window = config["comparison_window"]
        anchor = self.manifest["clock_anchor"]["monotonic_ns"]
        start = anchor + (config["warmup_seconds"] + window["start_seconds"]) * 1_000_000_000
        schedule = {"pid": os.getpid(), "target": config["cpu_target"],
            "quota_us": fault["quota_us"] if fault else None, "start_monotonic_ns": start,
            "end_monotonic_ns": start + window["duration_seconds"] * 1_000_000_000, "lease_id": self.manifest["fault_lease_id"]}
        nominal = config.get("nominal_quota_us")
        if nominal is not None:
            require(config["cpu_target"] in TARGETS and type(nominal) is int and 5000 <= nominal <= PERIOD_US
                and config.get("warmup_lead_in_seconds", 0) >= 12
                and (fault is None or fault["quota_us"] < nominal), "Invalid normal CPU quota design")
            schedule.update(nominal_quota_us=nominal,
                nominal_ready_by_monotonic_ns=anchor + config["warmup_lead_in_seconds"] * 1_000_000_000,
                finish_monotonic_ns=anchor + (config["warmup_seconds"] + config["duration_seconds"]) * 1_000_000_000)
            self.finish_monotonic_ns = schedule["finish_monotonic_ns"]
        atomic_json(self.directory / "cpu-schedule.json", schedule)
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        with (self.directory / "cpu-worker.log").open("xb") as log:
            self.process = subprocess.Popen([sys.executable, "-X", "utf8", "-m", "experiments.cpu_quota", str(self.run)],
                cwd=REPO, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, creationflags=flags)

    @property
    def errors(self):
        if self.process is None or self.process.poll() in (None, 0):
            return []
        result = self.directory / "cpu-observation.json"
        reason = read(result).get("error") if result.exists() else None
        return [reason or "CPU worker failed; inspect its observation and log"]

    def close(self):
        if self.closed or self.process is None:
            return
        self.closed = True
        if self.process.poll() is None:
            try:
                if self.finish_monotonic_ns is not None and time.perf_counter_ns() >= self.finish_monotonic_ns:
                    try:
                        self.process.wait(timeout=12)
                        return
                    except subprocess.TimeoutExpired:
                        pass
                atomic_json(self.directory / "cpu-cancel.json", {"requested_unix_ns": time.time_ns()})
                self.process.wait(timeout=90)
            except (OSError, subprocess.TimeoutExpired):
                # The journal and batch lock allow recovery even if the daemon is unavailable.
                pass


class CpuRunner(Runner):
    def fault_lease(self):
        return CpuLease(self.manifest)


if __name__ == "__main__":
    if sys.argv[1] == "--stats":
        print(json.dumps(read_engine_counters(sys.argv[2])))
    else:
        sys.exit(0 if worker(sys.argv[1]) else 1)
