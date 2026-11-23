"""Short functional demo: read-only traffic and rejected invalid transfers; no money moves."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.engine import http, sql
from experiments.fault_study import EXPECTED_DB, database_state
from experiments.protocol import REPO, atomic_json
from ml_api.replay import http_json
from ml_models import two_day_inputs as inputs


def main(output):
    output = inputs.confined(output, REPO.parent / "validation")
    if output.exists():
        raise ValueError("Use a new smoke output directory")
    monitor = http_json("http://127.0.0.1:18100/monitor/status")
    if not monitor.get("active"):
        raise ValueError("Start the live monitor first")
    before = database_state()
    if before != EXPECTED_DB:
        raise ValueError("Bank fixture is not clean")
    output.mkdir(parents=True)
    admin = http("/api/Auth/giris", body={"tcKimlikNo": "11111111111", "sifre": "12345"})[1]["token"]
    token = http("/api/Auth/giris", body={"tcKimlikNo": "22222222222", "sifre": "12345"})[1]["token"]
    fixture = json.loads(sql("SELECT json_build_object('id',hesap_id,'owner',musteri_id) FROM hesaplar ORDER BY hesap_id LIMIT 1"))
    account, account_owner = fixture["id"], fixture["owner"]
    code, _, _ = http(f"/api/Hesaplars/{account}", admin)
    if code != 200:
        raise ValueError(f"Existing account read returned HTTP {code}")
    counts, records = Counter(), []
    started = time.monotonic()
    next_read, next_risk, next_invalid = 0, 0, 70
    while time.monotonic() - started < 130:
        elapsed = time.monotonic() - started
        action, body, headers = None, None, None
        if 70 <= elapsed < 86 and elapsed >= next_invalid:
            # Transfer validates these fields before touching Account/Risk/DB.
            action, path, auth = "rejected_transfer", "/api/Transfer/execute", token
            body = {"gonderenId": 0, "aliciId": 0, "miktar": -1, "aciklama": "Live pipeline validation only"}
            headers = {"Idempotency-Key": str(uuid.uuid4())}
            next_invalid += 2
        elif elapsed >= next_risk:
            action, path, auth = "risk_summary", "/api/RiskMasasi/istatistikler", admin
            next_risk += 3
        elif elapsed >= next_read:
            action = "balance" if counts["balance"] <= counts["history"] else "history"
            path = f"/api/Hesaplars/{account}" if action == "balance" else f"/api/IslemHareketleri/Musteri/{account_owner}"
            auth = admin
            next_read += .5
        if action:
            begin = time.time_ns()
            status, _, _ = http(path, auth, body, headers=headers)
            expected = 400 if action == "rejected_transfer" else 200
            records.append({"action": action, "started_unix_ns": str(begin), "finished_unix_ns": str(time.time_ns()), "http_status": status})
            counts[action] += 1
            if status != expected:
                atomic_json(output / "unexpected-response.json", records[-1])
                raise ValueError(f"Unexpected {status} for {action}")
        else:
            time.sleep(.05)
        if int(elapsed) % 20 == 0 and action == "risk_summary":
            print({"elapsed_seconds": round(elapsed), "requests": sum(counts.values())}, flush=True)
    after = database_state()
    if before != after:
        raise ValueError("Bank fixture changed during read/rejected-request demo")
    # Wait only for remaining window closure plus the declared delivery grace.
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        state = http_json("http://127.0.0.1:18100/monitor/status")
        if not state.get("active"):
            raise ValueError("Live monitor stopped: " + str(state))
        time.sleep(1)
    directory = inputs.confined(monitor["run"], REPO / "observability/runs")
    manifest = inputs.read(directory / "manifest.json")
    atomic_json(output / "live-manifest.json", manifest)
    for name, expected in manifest["source_sha256"].items():
        source = REPO / name
        if inputs.file_hash(source) != expected:
            raise ValueError("Live source changed during the smoke: " + name)
        copied_source = output / "sources" / name
        copied_source.parent.mkdir(parents=True, exist_ok=True)
        copied_source.write_bytes(source.read_bytes())
    copied = []
    for name in ("requests.jsonl", "responses.jsonl", "events.jsonl"):
        raw = (directory / name).read_bytes() if (directory / name).exists() else b""
        raw = raw[:raw.rfind(b"\n") + 1]
        (output / name).write_bytes(raw)
        copied.append({"file": name, "prefix_bytes": len(raw), "sha256": inputs.file_hash(output / name)})
    responses = [json.loads(line) for line in (output / "responses.jsonl").read_text().splitlines()]
    max_coverage = max((r["response"]["coverage"]["ml_decided_services"] for r in responses), default=0)
    invalid_start = min(int(r["started_unix_ns"]) for r in records if r["http_status"] == 400)
    invalid_end = max(int(r["finished_unix_ns"]) for r in records if r["http_status"] == 400)
    relevant = [r for r in responses if int(r["response"]["asof_unix_ns"]) >= invalid_start
                and int(r["response"]["window_start_unix_ns"]) <= invalid_end + 10**10]
    detected = any(r["response"]["evidence"]["signals"]["application"] is True for r in relevant)
    result = {"scope": "functional live demo; not training or research evaluation", "run": str(directory),
        "passed": len(responses) >= 8 and max_coverage >= 3 and detected, "requests": dict(counts),
        "http_status": dict(Counter(str(r["http_status"]) for r in records)), "database_before": before, "database_after": after,
        "windows": len(responses), "max_ml_service_coverage": max_coverage, "rejected_request_application_alarm_observed": detected,
        "min_delivery_lag_seconds": min((r["window_delivery_lag_seconds"] for r in responses), default=None),
        "max_delivery_lag_seconds": max((r["window_delivery_lag_seconds"] for r in responses), default=None), "copied_prefixes": copied}
    atomic_json(output / "summary.json", result)
    (output / "traffic.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    inputs.finish(output, {"schema": "bank-live-smoke/1.0", "status": "completed", "passed": result["passed"],
        "source_sha256": {str(Path(__file__).relative_to(REPO)): inputs.file_hash(Path(__file__))}})
    print(result, flush=True)
    if not result["passed"]:
        raise ValueError("Functional live acceptance was not met; keep artifacts")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    main(parser.parse_args().output)
