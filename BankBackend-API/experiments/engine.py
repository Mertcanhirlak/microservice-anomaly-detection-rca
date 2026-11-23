import concurrent.futures
from copy import deepcopy
import hashlib
import json
import math
import os
import platform
import re
import subprocess
import threading
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from experiments import archive
from experiments.protocol import (ARCHIVE, CONTROL, LOCK, REPO, RUNS, SCHEMA, SERVICES,
    atomic_json, build_plan, canonical, digest, dispatch_allowed, load_config, percentile, request_identity)

BASE = "http://127.0.0.1:18081"


def utc(ns=None):
    return datetime.fromtimestamp((ns if ns is not None else time.time_ns()) / 1e9, timezone.utc).isoformat()


def command(*args, input_text=None):
    result = subprocess.run(["rtk", "proxy", *args], cwd=REPO, input=input_text,
                            capture_output=True, text=True, encoding="utf-8", timeout=60)
    if result.returncode:
        raise RuntimeError("Local command failed: " + result.stderr[-2000:])
    return result.stdout.strip()


def sql(statement, service="account-db", database="bank_accounts"):
    return command("docker", "compose", "-f", "compose.microservices.yml", "exec", "-T", service,
                   "psql", "-U", "postgres", "-d", database, "-X", "-v", "ON_ERROR_STOP=1", "-q", "-t", "-A", input_text=statement)


def http(path, token=None, body=None, headers=None, base=BASE):
    sent_headers = {"Content-Type": "application/json", **(headers or {})}
    if token:
        sent_headers["Authorization"] = "Bearer " + token
    request = Request(base + path, data=None if body is None else json.dumps(body).encode(), headers=sent_headers)
    try:
        response = urlopen(request, timeout=12)
    except HTTPError as error:
        response = error
    with response:
        content = response.read().decode("utf-8-sig")
        try:
            content = json.loads(content)
        except ValueError:
            pass
        return response.status, content, {name.lower(): value for name, value in response.headers.items()}


def stack_snapshot():
    identifiers = command("docker", "compose", "-f", "compose.microservices.yml", "ps", "-q").splitlines()
    if not identifiers:
        raise RuntimeError("Start the microservice environment first")
    containers = json.loads(command("docker", "inspect", *identifiers))
    result = {}
    for item in containers:
        name = item["Config"]["Labels"]["com.docker.compose.service"]
        result[name] = {"image_id": item["Image"], "image_tag": item["Config"]["Image"],
            "started_at": item["State"]["StartedAt"], "status": item["State"]["Status"]}
    if not SERVICES <= result.keys() or any(result[name]["status"] != "running" for name in SERVICES | {"otel-collector", "prometheus"}):
        raise RuntimeError("Required services are not running")
    return result


def source_snapshot(destination):
    names = command("git", "ls-files", "--cached", "--others", "--exclude-standard").splitlines()
    contents = {name: (REPO / name).read_bytes() for name in names
        if (REPO / name).is_file() and (Path(name).suffix in {".cs", ".csproj", ".sln", ".sql", ".yml", ".json", ".py", ".ps1"} or Path(name).name == "Dockerfile")}
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in contents.items()}
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as bundle:
        for name, data in contents.items():
            bundle.writestr(name, data)
    return {"base_commit": command("git", "rev-parse", "HEAD"), "local_changes": bool(command("git", "status", "--porcelain")),
            "files_sha256": hashes, "fingerprint": digest(hashes)}


class FaultLease:
    def __init__(self, manifest, *, refresh_owner=True):
        self.manifest = manifest
        self.refresh_owner = refresh_owner
        self.stop = threading.Event()
        self.thread = None
        self.errors = []
        self.claimed = False

    def _write(self):
        manifest = self.manifest
        if json.loads(LOCK.read_text(encoding="utf-8-sig")).get("run_id") != manifest["run_id"]:
            raise RuntimeError("Experiment lock ownership changed")
        if self.refresh_owner:
            atomic_json(LOCK, {"run_id": manifest["run_id"], "pid": os.getpid(), "run_path": str(manifest["run_path"]), "heartbeat_at_utc": utc()})
        fault = manifest["config"].get("fault")
        if fault:
            target = CONTROL / (fault["target"].removeprefix("bank-") + "-fault.json")
            if target.exists():
                prior = json.loads(target.read_text(encoding="utf-8-sig"))
                expired = datetime.fromisoformat(prior["expiresAtUtc"]) <= datetime.now(timezone.utc)
                if prior.get("leaseId") not in {None, manifest["fault_lease_id"]} and (self.claimed or not expired):
                    raise RuntimeError("Fault control ownership changed")
            atomic_json(target, {"leaseId": manifest["fault_lease_id"], "scope": fault.get("scope", "business"),
                "delayMs": fault.get("delay_ms", 0) if fault["kind"] == "delay" else 0,
                "fail": fault["kind"] == "error", "startsAtUtc": utc(manifest["fault_start_unix_ns"]),
                "expiresAtUtc": utc(manifest["fault_end_unix_ns"]), "validUntilUtc": utc(time.time_ns() + 15_000_000_000)})
            self.claimed = True

    def start(self):
        self._write()
        def loop():
            while not self.stop.wait(3):
                try:
                    self._write()
                except Exception as error:
                    self.errors.append(str(error))
                    return
        self.thread = threading.Thread(target=loop, daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(5)
        clear_own_fault(self.manifest)


def clear_own_fault(manifest):
    fault = manifest["config"].get("fault")
    if not fault:
        return
    path = CONTROL / (fault["target"].removeprefix("bank-") + "-fault.json")
    if path.exists() and json.loads(path.read_text(encoding="utf-8-sig")).get("leaseId") == manifest["fault_lease_id"]:
        atomic_json(path, {"leaseId": manifest["fault_lease_id"], "delayMs": 0, "fail": False, "expiresAtUtc": "2000-01-01T00:00:00Z"})


def owned_sql(manifest):
    fixtures = manifest.get("fixtures", [])
    if not fixtures:
        return "SELECT hesap_id FROM hesaplar WHERE false"
    if any(not re.fullmatch(r"EX[a-f0-9]{17}[AB]", item["number"]) or not isinstance(item["id"], int) for item in fixtures):
        raise ValueError("Unexpected fixture identity")
    return "SELECT hesap_id FROM hesaplar WHERE " + " OR ".join(f"(hesap_id={item['id']} AND hesap_no='{item['number']}')" for item in fixtures)


def reconcile(manifest, rows):
    owned = owned_sql(manifest)
    movements = f"SELECT islem_id FROM islem_hareketleri WHERE gonderen_hesap_id IN ({owned}) OR alici_hesap_id IN ({owned})"
    deadline = time.monotonic() + 35
    while True:
        state = json.loads(sql(f"SELECT json_build_object('accounts',(SELECT COUNT(*) FROM hesaplar WHERE hesap_id IN ({owned})),'balance',(SELECT SUM(bakiye) FROM hesaplar WHERE hesap_id IN ({owned})),'movements',(SELECT COUNT(*) FROM islem_hareketleri WHERE islem_id IN ({movements})),'pending_outbox',(SELECT COUNT(*) FROM risk_outbox WHERE delivered_at IS NULL AND movement_id IN ({movements})))"))
        if state["pending_outbox"] == 0 or time.monotonic() >= deadline:
            break
        time.sleep(1)
    receipts = {}
    transfer_rows = [row for row in rows if row["action"] == "transfer" and row.get("outcome") != "generator_drop"]
    for start in range(0, len(transfer_rows), 500):
        ids = ",".join("'" + request_identity(manifest["run_id"], row["seq"])[0] + "'" for row in transfer_rows[start:start+500])
        if ids:
            records = json.loads(sql(f"SELECT COALESCE(json_object_agg(operation_id,response_json->'Basarili'),'{{}}'::json) FROM transfer_requests WHERE actor_id=2 AND operation_id IN ({ids})"))
            receipts.update(records)
    success = [row for row in transfer_rows if row.get("http_status") == 200]
    state["success_receipts"] = sum(value is True for value in receipts.values())
    state["http_success_transfers"] = len(success)
    state["commits_without_success_response"] = state["success_receipts"] - len(success)
    state["passed"] = state["accounts"] == 2 and state["balance"] == 200000 and state["pending_outbox"] == 0 and state["movements"] == state["success_receipts"] and all(receipts.get(request_identity(manifest["run_id"], row["seq"])[0]) is True for row in success)
    return state


def cleanup(manifest, plan):
    owned = owned_sql(manifest)
    movements = f"SELECT islem_id FROM islem_hareketleri WHERE gonderen_hesap_id IN ({owned}) OR alici_hesap_id IN ({owned})"
    event_ids = sql(f"SELECT event_id FROM risk_outbox WHERE movement_id IN ({movements})").splitlines()
    sql(f"BEGIN; DELETE FROM risk_outbox WHERE movement_id IN ({movements}); DELETE FROM islem_hareketleri WHERE islem_id IN ({movements}); DELETE FROM hesaplar WHERE hesap_id IN ({owned}); COMMIT;")
    keys = [request_identity(manifest["run_id"], row["seq"])[0] for row in plan if row["action"] == "transfer"]
    for start in range(0, len(keys), 500):
        values = ",".join("'" + value + "'" for value in keys[start:start+500])
        sql(f"DELETE FROM transfer_requests WHERE actor_id=2 AND operation_id IN ({values})")
    for start in range(0, len(event_ids), 500):
        values = ",".join("'" + str(uuid.UUID(value)) + "'" for value in event_ids[start:start+500])
        sql(f"BEGIN; DELETE FROM risk_masasi WHERE event_id IN ({values}); DELETE FROM processed_events WHERE event_id IN ({values}); COMMIT;", "risk-db", "bank_risk")
    remaining = int(sql(f"SELECT COUNT(*) FROM hesaplar WHERE hesap_id IN ({owned})"))
    return {"passed": remaining == 0, "accounts_removed": len(manifest.get("fixtures", [])), "events_removed": len(event_ids)}


def write_report(run, manifest, result):
    rows = archive.read_jsonl(run / "requests.jsonl")
    lines = ["# Deney oturumu", "", f"Durum: **{manifest['status']}**. Kalite: **{result['passed']}**. Bu kısa oturum ML eğitimi için yeterli veri sayılmaz.", "",
        f"Plan hash: `{manifest['plan_sha256']}`", "", "| Ölçüm aralığı (s) | Gönderilen | HTTP hata | Gönderici kaybı | p50 (ms) | p95 (ms) |", "|---|---:|---:|---:|---:|---:|"]
    for start in range(0, manifest["config"]["duration_seconds"], 10):
        group = [row for row in rows if start*1e9 <= row["offset_ns"] < (start+10)*1e9]
        sent = [row for row in group if row.get("outcome") != "generator_drop"]
        latencies = [row["latency_ns"]/1e6 for row in sent]
        def display(value): return "—" if value is None else f"{value:.1f}"
        lines.append(f"| {start}–{start+10} | {len(sent)} | {sum(not 200 <= (row.get('http_status') or 0) < 300 for row in sent)} | {len(group)-len(sent)} | {display(percentile(latencies,.5))} | {display(percentile(latencies,.95))} |")
    lines += ["", "Arıza zamanları/uygulama kanıtı `labels/` ve manifesttedir; bu rapor model girdisi değildir.", "", f"Kalite sorunları: {', '.join(result['errors']) or 'yok'}.",
        "", "Dosyalar: [manifest](manifest.json), [kalite](quality.json), [istek planı](request-plan.jsonl), [istek sonuçları](requests.jsonl), [ham veri](raw/), [normalize veri](normalized/)."]
    (run / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def seal(run):
    checksums = {str(path.relative_to(run)).replace("\\", "/"): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in run.rglob("*") if path.is_file() and path.name not in {"manifest.json", "checksums.json", "seal.json"} and not path.name.endswith(".tmp")}
    atomic_json(run / "checksums.json", checksums)
    atomic_json(run / "seal.json", {"manifest_sha256": hashlib.sha256((run / "manifest.json").read_bytes()).hexdigest(),
        "checksums_sha256": hashlib.sha256((run / "checksums.json").read_bytes()).hexdigest()})


def validate(run):
    run = Path(run).resolve()
    sealed = json.loads((run / "seal.json").read_text())
    for name, field in (("manifest.json", "manifest_sha256"), ("checksums.json", "checksums_sha256")):
        if hashlib.sha256((run / name).read_bytes()).hexdigest() != sealed[field]:
            raise ValueError("Seal mismatch: " + name)
    hashes = json.loads((run / "checksums.json").read_text())
    for name, expected in hashes.items():
        path = (run / name).resolve()
        if not path.is_relative_to(run) or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError("Artifact checksum mismatch: " + name)
    manifest = json.loads((run / "manifest.json").read_text())
    result = archive.quality(run, manifest)
    return {"integrity_passed": True, "quality_passed": result["passed"], "status": manifest["status"], "artifacts": len(hashes), "errors": result["errors"]}


class Runner:
    def __init__(self, config_path, abort_after=None):
        self.config = load_config(config_path)
        self.plan = build_plan(self.config)
        self.run_id = str(uuid.uuid4())
        name = re.sub(r"[^a-zA-Z0-9_-]", "-", self.config.get("name", "session"))[:40]
        self.run = RUNS / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + name + "-" + self.run_id[:8])
        self.manifest = {"schema": SCHEMA, "run_id": self.run_id, "run_path": str(self.run), "config": self.config,
            "plan_sha256": digest(self.plan), "planned_request_count": len(self.plan), "fault_lease_id": str(uuid.uuid4()),
            "created_at_utc": utc(), "status": "preparing", "fixtures": [], "timing_policy": {"metric_export_seconds": 5,
                "client_clock": {"name": "perf_counter_ns", **vars(time.get_clock_info("perf_counter"))},
                "prometheus_scrape_seconds": 5, "sampling": "always-on", "remote_parent": "non-exported load generator parent",
                "time_unit": "unix_nanoseconds", "trace_flush_grace_seconds": 15}}
        self.abort_after = abort_after
        self.fault = None
        self.rows = []
        self.output_lock = threading.Lock()

    def save(self, phase=None):
        if phase:
            self.manifest["phase"] = phase
        self.write_manifest(self.manifest, announce=bool(phase))

    def write_manifest(self, manifest, *, announce):
        atomic_json(self.run / "manifest.json", manifest)
        if announce:
            print(canonical({"run": self.run.name, "phase": manifest["phase"]}), flush=True)

    def prepare(self):
        for path in CONTROL.glob("*-fault.json"):
            document = json.loads(path.read_text(encoding="utf-8-sig"))
            if (document.get("fail") or document.get("delayMs", 0) > 0) and datetime.fromisoformat(document["expiresAtUtc"]) > datetime.now(timezone.utc):
                raise RuntimeError("An existing fault control is active; clear it before starting")
        self.manifest["stack_before"] = stack_snapshot()
        self.manifest["source"] = source_snapshot(self.run / "source-snapshot.zip")
        self.manifest["host"] = {"platform": platform.platform(), "logical_processors": os.cpu_count(), "python": platform.python_version()}
        if not all((ARCHIVE / "metrics" / (service + ".jsonl")).exists() for service in SERVICES):
            raise RuntimeError("Persistent Collector metrics are not ready; use Start-Microservices.ps1")
        status, config, _ = http("/api/v1/status/config", base="http://127.0.0.1:19090")
        if status != 200 or "otel-collector:8888" not in config["data"]["yaml"]:
            raise RuntimeError("Prometheus self-monitoring config is not loaded; restart/reload through Start-Microservices.ps1")
        self.admin = http("/api/Auth/giris", body={"tcKimlikNo": "11111111111", "sifre": "12345"})[1]["token"]
        self.token = http("/api/Auth/giris", body={"tcKimlikNo": "22222222222", "sifre": "12345"})[1]["token"]
        for suffix in ("A", "B"):
            number = "EX" + self.run_id.replace("-", "")[:17] + suffix
            code, account, _ = http("/api/Hesaplars", self.admin,
                {"musteriId": 2, "hesapNo": number, "hesapTuru": "VADESIZ", "bakiye": 100000, "aktifMi": True})
            if code != 201:
                raise RuntimeError("Could not create a run-owned account: " + str(code))
            self.manifest["fixtures"].append({"id": account["hesapId"], "number": number})
            self.save()

    def execute_request(self, row, scheduled_ns, output, *, dispatch_timing=None):
        worker_started_ns = time.perf_counter_ns()
        started = time.time_ns()
        key, trace_id, parent = request_identity(self.run_id, row["seq"])
        headers = {"traceparent": f"00-{trace_id}-{parent}-01"}
        account = self.manifest["fixtures"][row["sender_ordinal"]]["id"]
        if row["action"] == "transfer":
            headers["Idempotency-Key"] = key
            path = "/api/Transfer/execute"
            body = {"gonderenId": account, "aliciId": self.manifest["fixtures"][1-row["sender_ordinal"]]["id"],
                    "miktar": row["amount_cents"]/100, "aciklama": "Experiment transfer"}
        else:
            path = f"/api/Hesaplars/{account}" if row["action"] == "balance" else "/api/IslemHareketleri/Musteri/2"
            body = None
        record = {**row, "trace_id": trace_id, "remote_parent_span_id": parent, "started_unix_ns": started,
            "scheduled_unix_ns": self.manifest["measurement_start_unix_ns"] + row["offset_ns"],
            "dispatch_lag_ns": max(0, worker_started_ns-scheduled_ns)}
        http_started_ns = time.perf_counter_ns()
        try:
            status, _, response_headers = http(path, self.token, body, headers)
        except (URLError, TimeoutError, ConnectionError, OSError) as error:
            http_finished_ns = time.perf_counter_ns()
            record.update({"outcome": "transport_error", "http_status": None, "error_type": type(error).__name__})
        else:
            http_finished_ns = time.perf_counter_ns()
            record.update({"outcome": "http", "http_status": status, "response_trace_id": response_headers.get("x-trace-id")})
        record.update({"finished_unix_ns": time.time_ns(), "latency_ns": time.perf_counter_ns()-worker_started_ns,
                       "dispatch_timing": {**(dispatch_timing or {}), "scheduled_ns": scheduled_ns,
                                           "worker_started_ns": worker_started_ns, "http_started_ns": http_started_ns,
                                           "http_finished_ns": http_finished_ns}})
        self.record(record, output)

    def record(self, record, output):
        with self.output_lock:
            self.rows.append(record)
            output.write(canonical(record)+"\n")
            output.flush()

    def fault_lease(self):
        fault = self.config.get("fault")
        if fault and fault["kind"] == "cpu_quota":
            raise ValueError("Use the matched CPU study runner for a CPU quota")
        return FaultLease(self.manifest)

    def traffic(self):
        anchor = time.perf_counter_ns()
        wall = time.time_ns()
        self.manifest["capture_start_unix_ns"] = wall
        self.manifest["measurement_start_unix_ns"] = wall + self.config["warmup_seconds"]*1_000_000_000
        self.manifest["measurement_end_unix_ns"] = self.manifest["measurement_start_unix_ns"] + self.config["duration_seconds"]*1_000_000_000
        self.manifest["clock_anchor"] = {"utc_unix_ns": wall, "monotonic_ns": anchor}
        self.manifest["timing_policy"]["dispatch_schema"] = "bank-dispatch-timing/1.0"
        if self.config.get("fault"):
            self.manifest["fault_start_unix_ns"] = self.manifest["measurement_start_unix_ns"] + self.config["fault"]["start_seconds"]*1_000_000_000
            self.manifest["fault_end_unix_ns"] = self.manifest["fault_start_unix_ns"] + self.config["fault"]["duration_seconds"]*1_000_000_000
        self.fault = self.fault_lease()
        self.fault.start()
        self.save("warmup")
        futures = set()
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=self.config["max_in_flight"])
        progress_executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        heartbeat = None
        last_heartbeat = 0
        output = (self.run / "requests.jsonl").open("w", encoding="utf-8")
        try:
            for row in self.plan:
                target = anchor + self.config["warmup_seconds"]*1_000_000_000 + row["offset_ns"]
                while time.perf_counter_ns() < target:
                    if self.abort_after is not None and time.perf_counter_ns()-anchor >= self.abort_after*1e9:
                        raise InterruptedError("Requested cancellation probe")
                    time.sleep(max(0, min(.05, (target-time.perf_counter_ns())/1e9)))
                done = {future for future in futures if future.done()}
                for future in done:
                    future.result()
                futures.difference_update(done)
                if self.fault.errors:
                    raise RuntimeError(self.fault.errors[0])
                now = time.perf_counter_ns()
                allowed, reason = dispatch_allowed(now, target, len(futures), self.config["max_in_flight"], self.config["max_dispatch_lag_ms"]*1_000_000)
                dispatch_timing = {"scheduled_ns": target, "admission_checked_ns": now}
                if not allowed:
                    self.record({**row, "outcome": "generator_drop", "reason": reason, "dispatch_lag_ns": now-target,
                                 "dispatch_timing": dispatch_timing}, output)
                else:
                    dispatch_timing["enqueue_requested_ns"] = time.perf_counter_ns()
                    futures.add(executor.submit(self.execute_request, row, target, output, dispatch_timing=dispatch_timing))
                # A slow manifest write must not delay dispatch or build up a queue of snapshots.
                if now-last_heartbeat >= 5_000_000_000 and (heartbeat is None or heartbeat.done()):
                    if heartbeat is not None:
                        heartbeat.result()
                    elapsed = (now-anchor)/1e9-self.config["warmup_seconds"]
                    self.manifest["dispatched_so_far"] = row["seq"]
                    self.manifest["phase"] = "warmup" if elapsed < 0 else "measurement"
                    heartbeat = progress_executor.submit(self.write_manifest, deepcopy(self.manifest), announce=True)
                    last_heartbeat = now
            for future in concurrent.futures.as_completed(futures):
                future.result()
            while time.perf_counter_ns() < anchor + (self.config["warmup_seconds"]+self.config["duration_seconds"])*1_000_000_000:
                time.sleep(.02)
            if heartbeat is not None:
                heartbeat.result()
        except BaseException:
            self.fault.close()
            raise
        finally:
            self.fault.close()
            executor.shutdown(wait=True)
            progress_executor.shutdown(wait=True)
            output.flush()
            os.fsync(output.fileno())
            output.close()
            self.manifest["clock_elapsed_difference_ns"] = abs((time.time_ns()-wall)-(time.perf_counter_ns()-anchor))

    def finalize(self):
        self.save("reconciliation")
        try:
            self.manifest["reconciliation"] = reconcile(self.manifest, self.rows) if len(self.manifest["fixtures"]) == 2 else {"passed": False}
        except Exception as error:
            self.manifest["reconciliation"] = {"passed": False, "error": str(error)}
        if "capture_start_unix_ns" in self.manifest:
            self.save("telemetry_drain")
            time.sleep(15)
            self.manifest["capture_end_unix_ns"] = time.time_ns()
            fault = self.config.get("fault")
            if fault and fault["kind"] != "cpu_quota":
                source = REPO / "experiments/receipts" / (fault["target"]+".json")
                if source.exists():
                    atomic_json(self.run / "labels/fault-receipt.json", json.loads(source.read_text(encoding="utf-8-sig")))
            atomic_json(self.run / "labels/condition.json", {"fault": fault, "fault_start_unix_ns": self.manifest.get("fault_start_unix_ns"),
                "fault_end_unix_ns": self.manifest.get("fault_end_unix_ns"), "lease_id": self.manifest["fault_lease_id"]})
            self.save("archive_export")
            archive.extract(self.run, self.manifest["capture_start_unix_ns"], self.manifest["capture_end_unix_ns"])
            start, end = self.manifest["capture_start_unix_ns"], self.manifest["capture_end_unix_ns"]
            query = '{job=~"bank-services|otel-collector"}[' + str(math.ceil((end-start)/1e9)+1) + 's]'
            status, document, _ = http("/api/v1/query?"+urlencode({"query": query, "time": f"{end/1e9:.6f}"}), base="http://127.0.0.1:19090")
            if status != 200 or document.get("status") != "success":
                raise RuntimeError("Prometheus raw scrape snapshot failed")
            for series in document["data"]["result"]:
                series["values"] = [point for point in series["values"] if start <= round(point[0]*1e9) <= end]
            atomic_json(self.run / "raw/prometheus-scrapes.json", document)
        self.save("cleanup")
        self.manifest["cleanup"] = cleanup(self.manifest, self.plan)

    def run_session(self):
        CONTROL.mkdir(parents=True, exist_ok=True)
        batch = CONTROL / "fault-study.lock"
        if batch.exists() and json.loads(batch.read_text(encoding="utf-8"))["pid"] != os.getpid():
            raise RuntimeError("Another active or interrupted fault study owns the environment")
        if LOCK.exists():
            raise RuntimeError("Another active or interrupted session owns experiment.lock")
        self.run.mkdir(parents=True)
        (self.run / "request-plan.jsonl").write_text("".join(canonical(row)+"\n" for row in self.plan), encoding="utf-8")
        self.save("preparing")
        descriptor = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        with os.fdopen(descriptor, "w", encoding="utf-8") as owner:
            json.dump({"run_id": self.run_id, "pid": os.getpid(), "run_path": str(self.run)}, owner)
            owner.flush()
            os.fsync(owner.fileno())
        try:
            # Recheck after acquiring experiment.lock, closing the race with a
            # batch collector claiming the environment between the two checks.
            if batch.exists() and json.loads(batch.read_text(encoding="utf-8"))["pid"] != os.getpid():
                raise RuntimeError("Another active or interrupted fault study owns the environment")
            self.prepare()
            self.traffic()
        except (KeyboardInterrupt, InterruptedError) as error:
            self.manifest["interrupted"] = True
            self.manifest["execution_error"] = str(error) or "Keyboard interrupt"
        except Exception as error:
            self.manifest["execution_error"] = str(error)
        finally:
            if self.fault:
                self.fault.close()
            try:
                self.finalize()
            except Exception as error:
                self.manifest["execution_error"] = str(error)
                try:
                    self.manifest["cleanup"] = cleanup(self.manifest, self.plan)
                except Exception as cleanup_error:
                    self.manifest["cleanup"] = {"passed": False, "error": str(cleanup_error)}
            result = archive.quality(self.run, self.manifest)
            self.manifest["status"] = "aborted" if self.manifest.get("interrupted") else "completed" if result["passed"] else "failed"
            self.manifest["finished_at_utc"] = utc()
            atomic_json(self.run / "quality.json", result)
            write_report(self.run, self.manifest, result)
            self.save("finished")
            seal(self.run)
            if self.manifest.get("cleanup", {}).get("passed") and LOCK.exists() and json.loads(LOCK.read_text()).get("run_id") == self.run_id:
                LOCK.unlink()
        return self.run, result


def recover(run):
    run = Path(run).resolve()
    if not run.is_relative_to(RUNS.resolve()):
        raise ValueError("Recovery is limited to this repository's run directory")
    owner = json.loads(LOCK.read_text())
    manifest = json.loads((run / "manifest.json").read_text())
    if owner.get("run_id") != manifest["run_id"]:
        raise ValueError("Lock belongs to another session")
    pid = int(owner["pid"])
    if os.name == "nt":
        alive = command("powershell", "-NoProfile", "-Command", f"if (Get-Process -Id {pid} -ErrorAction SilentlyContinue) {{ Write-Output 'alive' }}") == "alive"
    else:
        try:
            os.kill(pid, 0)
            alive = True
        except ProcessLookupError:
            alive = False
    if alive:
        raise RuntimeError("The recorded process is still alive; recovery refused")
    clear_own_fault(manifest)
    # Let an already accepted request finish before deleting its accounts. The
    # longest supported injected delay is 10s and the client timeout is 12s.
    time.sleep(15)
    manifest["interrupted"] = True
    manifest["status"] = "recovered_partial"
    manifest["execution_error"] = "Recovered after process termination; this is not a completed session"
    request_file = run / "requests.jsonl"
    try:
        rows = archive.read_jsonl(request_file)
    except (ValueError, UnicodeDecodeError):
        data = request_file.read_bytes()
        lines = data.splitlines(keepends=True)
        rows = []
        for index, line in enumerate(lines):
            try:
                rows.append(json.loads(line))
            except (ValueError, UnicodeDecodeError):
                if index != len(lines)-1:
                    raise ValueError("Request log corruption before its tail requires manual inspection")
                (run / "requests-before-recovery.bin").write_bytes(data)
                request_file.write_text("".join(canonical(row)+"\n" for row in rows), encoding="utf-8")
                manifest["request_tail_recovered"] = True
    # A crash can happen after account creation but before its ID was saved.
    prefix = "EX" + uuid.UUID(manifest["run_id"]).hex[:17]
    discovered = json.loads(sql("SELECT COALESCE(json_agg(json_build_object('id',hesap_id,'number',hesap_no)),'[]'::json) FROM hesaplar WHERE musteri_id=2 AND hesap_no IN ('"+prefix+"A','"+prefix+"B')"))
    manifest["fixtures"] = discovered
    try:
        manifest["reconciliation"] = reconcile(manifest, rows) if len(discovered) == 2 else {"passed": False}
    except Exception as error:
        manifest["reconciliation"] = {"passed": False, "error": str(error)}
    if manifest.get("capture_start_unix_ns"):
        manifest["capture_end_unix_ns"] = time.time_ns()
        archive.extract(run, manifest["capture_start_unix_ns"], manifest["capture_end_unix_ns"])
    manifest["cleanup"] = cleanup(manifest, archive.read_jsonl(run / "request-plan.jsonl"))
    result = archive.quality(run, manifest)
    atomic_json(run / "quality.json", result)
    atomic_json(run / "manifest.json", manifest)
    write_report(run, manifest, result)
    seal(run)
    if manifest["cleanup"]["passed"]:
        LOCK.unlink()
    return run, result
