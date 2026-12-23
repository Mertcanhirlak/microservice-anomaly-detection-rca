"""A bounded, local live adapter. It never changes faults, quotas or bank data."""

from collections import deque
import hashlib
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import threading
import time
import uuid
from urllib.request import Request, urlopen

from experiments.protocol import ARCHIVE, CONTROL, REPO, atomic_json, digest
from ml_api.replay import http_json
from ml_live.http_source import POLICY_VERSION
from ml_live.stream import NS, WIDTH, WindowStream
from ml_live.tailer import JsonlTail
from ml_models.v2_training import process_alive
from ml_live import session_binding, resources

STATE = REPO.parent / "tmp/ml-live"
RUNS = REPO / "observability/runs"


class CpuWorker:
    def __init__(self):
        self.frames = queue.Queue(maxsize=8)
        self.dropped = 0
        self.process = subprocess.Popen([getattr(sys, "_base_executable", sys.executable), "-X", "utf8", "-B", "-m", "ml_live.docker_source", str(os.getpid())],
            cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()

    def _read(self):
        for line in self.process.stdout:
            try:
                value = json.loads(line)
            except ValueError:
                value = {"error": "Invalid counter worker frame"}
            try:
                self.frames.put_nowait(value)
            except queue.Full:
                try:
                    self.frames.get_nowait()
                except queue.Empty:
                    pass
                self.dropped += 1
                try:
                    self.frames.put_nowait(value)
                except queue.Full:
                    self.dropped += 1

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=3)
        self.thread.join(timeout=2)
        self.process.stdout.close()


def experiment_active():
    return any((CONTROL / n).exists() for n in ("experiment.lock", "fault-study.lock"))


def run(url="http://127.0.0.1:18100", max_minutes=60, grace_seconds=15, instance_id=None, session_token=None):
    binding = session_binding.load(session_token) if session_token else None
    if session_token and binding is None:
        raise ValueError("Registered live session permission is invalid")
    if experiment_active() and binding is None:
        raise ValueError("Finish or pause the existing collection before starting live monitoring")
    health = http_json(url + "/health")
    if health.get("service") != "bank-ml-analysis" or not health.get("ready") or not health.get("live_monitor_supported"):
        raise ValueError("Start the local ML API first")
    if binding and (not health.get("live_validation_supported") or health["instance_id"] != binding["api_instance_id"]):
        raise ValueError("Registered API instance differs")
    if not 1 <= max_minutes <= 300 or not 5 <= grace_seconds <= 30:
        raise ValueError("Invalid live monitoring budget or grace")
    STATE.mkdir(parents=True, exist_ok=True)
    owner_path = STATE / "owner.json"
    if owner_path.exists():
        old = json.loads(owner_path.read_text())
        if process_alive(old["pid"]):
            raise ValueError("A live monitor already owns the stream")
        old_path = STATE / ("stale-owner-" + uuid.uuid4().hex + ".json")
        owner_path.replace(old_path)
    name = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-live-" + uuid.uuid4().hex[:8]
    directory = Path(binding["run_path"]) / "live" if binding else RUNS / name
    directory.mkdir(parents=True, exist_ok=False)
    identity = instance_id or str(uuid.uuid4())
    owner = {"pid": os.getpid(), "instance_id": identity, "run": str(directory)}
    with owner_path.open("x", encoding="utf-8") as stream:
        json.dump(owner, stream)
    (STATE / "stop-request.json").unlink(missing_ok=True)
    status = {"schema": "bank-live-monitor/1.0", **owner, "status": "starting", "windows": 0, "epoch": 0,
              "grace_seconds": grace_seconds, "api_url": url, "api_instance_id": health["instance_id"],
              "scope": "engineering_live_demo", "training_data": False}
    if binding:
        status.update(scope="preregistered_live_technical_pilot", protocol_sha256=binding["protocol_sha256"])
    sources = {str(p.relative_to(REPO)): hashlib.sha256(p.read_bytes()).hexdigest()
               for p in [*sorted((REPO / "ml_live").glob("*.py")), REPO / "ml_data/windowing.py",
                         REPO / "ml_data/readers.py", REPO / "scripts/evaluate_http_error_sources.py"]}
    status["adapter_sha256"] = digest(sources)
    atomic_json(directory / "manifest.json", {"source_sha256": sources, "api_identities": health["identities"],
                "scope": status["scope"], "training_data": False,
                "origin_policy": "registered measurement start" if binding else "next UTC ten-second boundary",
                "session_binding": {k: v for k, v in binding.items() if k != "token"} if binding else None,
                "grace_seconds": grace_seconds, "max_minutes": max_minutes})
    recent = deque(maxlen=30)
    windows = deque(maxlen=recent.maxlen)
    latest = None
    atomic_json(STATE / "recent.json", {"instance_id": identity, "run": str(directory), "latest": None, "recent": []})
    atomic_json(STATE / "windows.json", {"instance_id": identity, "windows": []})
    worker = None
    clock_start, wall_start = time.monotonic(), time.time_ns()
    previous_tick = clock_start
    tails, engine = {}, None
    cpu_seen = time.monotonic()
    next_publish = 0

    def event(value):
        with (directory / "events.jsonl").open("a", encoding="utf-8") as file:
            file.write(json.dumps({"observed_unix_ns": str(time.time_ns()), **value}) + "\n")

    def publish():
        status.update(heartbeat_unix_ns=str(time.time_ns()), pending_events=len(engine.pending) if engine else 0,
                      statistics=dict(engine.stats) if engine else {})
        atomic_json(STATE / "status.json", status)
        atomic_json(directory / "status.json", status)
        if binding and worker:
            journal("resources", {"processes": {"monitor": resources.sample(os.getpid()),
                    "counter_worker": resources.sample(worker.process.pid), "api": resources.sample(health["pid"])}})

    def journal(kind, value):
        if binding:
            with (directory / "input-journal.jsonl").open("a", encoding="utf-8") as file:
                file.write(json.dumps({"kind": kind, "observed_unix_ns": str(time.time_ns()), **value}, allow_nan=False) + "\n")

    def epoch(generations, reason):
        nonlocal engine, tails, latest
        now = time.time_ns()
        backfill = bool(binding and binding.get("archive_backfill"))
        if binding:
            if engine is not None or generations != binding["generations"]:
                raise ValueError("Registered session cannot reset its generation or history")
            origin, capture = int(binding["reference_start_unix_ns"]), int(binding["capture_start_unix_ns"])
            deadline = origin - 10 * NS if backfill else capture + 12 * NS
            if now > deadline:
                raise ValueError("Live observer missed its registered startup deadline")
        else:
            origin, capture = ((now + WIDTH - 1) // WIDTH) * WIDTH, now
        engine = WindowStream(origin, capture, generations, grace_seconds, retain_spans=True)
        # Registered pilot spools were isolated before preparation. Catch up from
        # their start and let WindowStream discard events preceding capture.
        tails = {s: JsonlTail(ARCHIVE / s, from_end=not backfill) for s in ("metrics", "traces")}
        latest = None
        atomic_json(STATE / "recent.json", {"instance_id": identity, "run": str(directory), "latest": None, "recent": list(recent)})
        status.update(epoch=status["epoch"] + 1, status="warming", reference_start_unix_ns=str(origin),
                      capture_start_unix_ns=str(capture), epoch_reason=reason)
        event({"kind": "epoch_start", "epoch": status["epoch"], "reason": reason, "generations": generations,
               "archive_backfill": backfill, "startup_lag_seconds": (now - capture) / NS})

    try:
        # Existing clock acceptance is used once, outside any research capture.
        from experiments.cpu_study import check_clock
        checked = binding["clock_check"] if binding else check_clock()
        if not checked["passed"]:
            raise ValueError("Host and Docker clock check failed")
        event({"kind": "clock_check", "result": checked})
        worker = CpuWorker()
        publish()
        previous_tick = time.monotonic()
        while time.monotonic() - clock_start < max_minutes * 60:
            now, mono = time.time_ns(), time.monotonic()
            drift = abs((now - wall_start) / NS - (mono - clock_start))
            if drift > .5 or mono - previous_tick > 10:
                status["status"] = "stopped_clock_or_poll_gap"
                event({"kind": "clock_or_poll_gap", "drift_seconds": drift, "poll_gap_seconds": mono - previous_tick})
                break
            previous_tick = mono
            if engine is None and mono - clock_start > 25:
                raise ValueError("No valid five-service Docker snapshot within startup budget")
            if (binding and session_binding.load(session_token, health["instance_id"]) is None) or (not binding and experiment_active()):
                status["status"] = "stopped_for_collection"
                break
            if (STATE / "stop-request.json").exists():
                status["status"] = "stopped_by_operator"
                break
            if shutil.disk_usage(directory).free < 512 * 1024**2:
                status["status"] = "stopped_disk_budget"
                break
            if sum(p.stat().st_size for p in directory.glob("*.jsonl")) > 128 * 1024**2:
                status["status"] = "stopped_output_budget"
                break
            while True:
                try:
                    frame = worker.frames.get_nowait()
                except queue.Empty:
                    break
                cpu_seen = mono
                if "error" in frame:
                    event({"kind": "counter_unavailable", "error": frame["error"]})
                    status["counter_status"] = "unavailable"
                    continue
                if frame.get("transport_retries", 0):
                    status["counter_transport_retries"] = status.get("counter_transport_retries", 0) + frame["transport_retries"]
                    event({"kind": "counter_transport_recovered", "retries": frame["transport_retries"]})
                if engine is None or frame["generations"] != engine.generations:
                    epoch(frame["generations"], "initial" if engine is None else "application_generation_changed")
                journal("cpu", {"samples": frame["samples"]})
                engine.feed_cpu(frame["samples"])
                status["counter_status"] = "available"
            if mono - cpu_seen > 8:
                event({"kind": "counter_worker_timeout"})
                worker.close()
                worker = CpuWorker()
                cpu_seen = mono
                status["counter_status"] = "restarting"
            if engine is not None:
                reset = False
                for signal, tail in tails.items():
                    for document in tail.poll():
                        journal("document", {"signal": signal, "document": document})
                        engine.feed_document(signal, document)
                    if tail.notices:
                        for notice in tail.notices:
                            event(notice)
                        tail.notices.clear()
                        reset = True
                if reset:
                    epoch(engine.generations, "source_gap_or_invalid_line")
                while engine.ready(now):
                    journal("close", {"window_index": engine.closed + 1})
                    payload = engine.close(engine.closed + 1)
                    with (directory / "requests.jsonl").open("a", encoding="utf-8") as file:
                        file.write(json.dumps({"epoch": status["epoch"], "payload": payload}, allow_nan=False) + "\n")
                    before = time.time_ns()
                    if binding:
                        request = Request(url + "/analyze-window", data=json.dumps(payload, allow_nan=False).encode(),
                                          headers={"Content-Type": "application/json", session_binding.HEADER: session_token})
                        with urlopen(request, timeout=5) as received:
                            response = json.loads(received.read())
                    else:
                        response = http_json(url + "/analyze-window", payload)
                    delivered = time.time_ns()
                    if response["identities"] != health["identities"]:
                        raise ValueError("ML API identity changed; restart the monitor")
                    envelope = {"source": "live_otlp", "epoch": status["epoch"], "delivered_unix_ns": str(delivered),
                        "window_delivery_lag_seconds": (delivered - int(response["asof_unix_ns"])) / NS,
                        "api_seconds": (delivered - before) / NS, "response": response,
                        "http_source": engine.http_source_evidence(), "http_source_policy": POLICY_VERSION,
                        "http_status_counts": engine.http_status_counts}
                    with (directory / "responses.jsonl").open("a", encoding="utf-8") as file:
                        file.write(json.dumps(envelope, allow_nan=False) + "\n")
                    latest = {**envelope, "request_json": json.dumps(payload, allow_nan=False)}
                    windows.appendleft(latest)
                    recent.appendleft({"epoch": status["epoch"], "window_index": response["window_index"], "asof_utc": response["asof_utc"],
                        "asof_unix_ns": response["asof_unix_ns"],
                        "signals": response["evidence"]["signals"], "source_candidate": response["evidence"]["application_source_candidate"]
                            or response["evidence"]["ml_source_candidate"], "coverage": response["coverage"],
                        "http_source": envelope["http_source"]})
                    # Make the window available before its summary can be selected.
                    atomic_json(STATE / "windows.json", {"instance_id": identity, "windows": list(windows)})
                    atomic_json(STATE / "recent.json", {"instance_id": identity, "run": str(directory), "latest": latest, "recent": list(recent)})
                    status.update(windows=status["windows"] + 1, status="running", last_asof_unix_ns=response["asof_unix_ns"],
                                  ml_decided_services=response["coverage"]["ml_decided_services"],
                                  last_delivery_lag_seconds=envelope["window_delivery_lag_seconds"])
                    for notice in engine.notices:
                        event(notice)
                    engine.notices.clear()
                    if binding and engine.closed + 1 == binding["window_count"]:
                        status["status"] = "completed_session"
                        break
                if worker.dropped:
                    event({"kind": "counter_frames_dropped", "count": worker.dropped})
                    worker.dropped = 0
                if status["status"] == "completed_session":
                    break
            if mono >= next_publish:
                publish()
                next_publish = mono + 2
            time.sleep(.25)
        else:
            status["status"] = "completed_budget"
    except KeyboardInterrupt:
        status["status"] = "stopped_by_operator"
    except Exception as error:
        status.update(status="failed", error=str(error))
        event({"kind": "monitor_failed", "error": str(error)})
        raise
    finally:
        if worker:
            worker.close()
        publish()
        if owner_path.exists() and json.loads(owner_path.read_text()) == owner:
            owner_path.unlink()
    return status


def stop():
    STATE.mkdir(parents=True, exist_ok=True)
    atomic_json(STATE / "stop-request.json", {"requested_unix_ns": str(time.time_ns())})
    return {"stop_requested": True}
