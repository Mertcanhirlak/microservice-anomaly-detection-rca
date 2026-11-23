"""Real HTTP/PostgreSQL/Jaeger/Prometheus acceptance checks; Python 3 standard library."""
import argparse
import concurrent.futures
import json
import subprocess
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from jaeger_acceptance import wait_for_trace

REPO = Path(__file__).resolve().parents[1]
if any((REPO / "experiments/control" / name).exists() for name in ("experiment.lock", "fault-study.lock")):
    raise SystemExit("An experiment owns the environment; acceptance checks cannot run now.")
parser = argparse.ArgumentParser()
parser.add_argument("--output", type=Path, default=REPO.parent / "validation/service-split")
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=True)
BASE = "http://127.0.0.1:18081"
checks, accounts, keys, events, trace_ids = [], [], [], [], {}
report = {"started_at_utc": datetime.now(timezone.utc).isoformat(), "checks": checks, "fault_events": events, "trace_polls": {}}


def check(name, condition, detail=None):
    checks.append({"name": name, "passed": bool(condition), "detail": detail})
    if not condition:
        raise AssertionError(f"{name}: {detail}")


def http(path, token=None, data=None, key=None, base=BASE, *, timeout=20):
    headers = {}
    if token:
        headers["Authorization"] = "Bearer " + token
    if key:
        headers["Idempotency-Key"] = key
    payload = None if data is None else json.dumps(data).encode()
    if payload is not None:
        headers["Content-Type"] = "application/json"
    request = Request(base + path, data=payload, headers=headers)
    start = time.monotonic()
    try:
        response = urlopen(request, timeout=timeout)
    except HTTPError as error:
        response = error
    with response:
        body = response.read().decode("utf-8-sig")
        try:
            body = json.loads(body)
        except ValueError:
            pass
        return response.status, body, dict(response.headers), time.monotonic() - start


def sql(statement, service="account-db", database="bank_accounts"):
    result = subprocess.run(["rtk", "proxy", "docker", "compose", "-f", "compose.microservices.yml",
                             "exec", "-T", service, "psql", "-U", "postgres", "-d", database,
                             "-v", "ON_ERROR_STOP=1", "-Atc", statement], cwd=REPO, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(result.stderr)
    return result.stdout.strip()


def new_key():
    key = str(uuid.uuid4())
    keys.append(key)
    return key


def transfer(token, body, name, expected=200, key=None):
    key = key or new_key()
    result = http("/api/Transfer/execute", token, body, key)
    check(name, result[0] == expected, {"status": result[0], "elapsed_seconds": result[3], "body": result[1]})
    trace = next((v for k, v in result[2].items() if k.lower() == "x-trace-id"), None)
    check(name + " trace header", bool(trace))
    trace_ids[name] = trace
    return key, result


def control(delay=0, fail=False, seconds=25):
    directory = REPO / "experiments/control"
    directory.mkdir(parents=True, exist_ok=True)
    document = {"delayMs": delay, "fail": fail,
                "expiresAtUtc": (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()}
    temporary = directory / (uuid.uuid4().hex + ".tmp")
    temporary.write_text(json.dumps(document), encoding="utf-8")
    temporary.replace(directory / "account-fault.json")
    events.append({"recorded_at_utc": datetime.now(timezone.utc).isoformat(), "target": "bank-account", **document})


def trace_checks(name, minimum_account_seconds=0):
    trace_id = trace_ids[name]

    def read_trace(timeout):
        status, body, _, _ = http("/api/traces/" + trace_id, base="http://127.0.0.1:16686", timeout=timeout)
        return body if status == 200 else None

    document, results, polls = wait_for_trace(read_trace, minimum_account_seconds)
    report["trace_polls"][name] = polls
    if document is None:
        raise AssertionError(f"{name} trace export returned no spans for {trace_id} after {polls} polls")
    (args.output / (name + "-trace.json")).write_text(json.dumps(document, indent=2), encoding="utf-8")
    for suffix, passed, detail in results:
        check(name + " " + suffix, passed, detail)


try:
    control(seconds=-1)
    check("gateway health", http("/health")[0] == 200)
    check("existing login page", http("/")[0] == 200)
    check("existing customer page", http("/dashboard.html")[0] == 200)
    admin_response = http("/api/Auth/giris", data={"tcKimlikNo": "11111111111", "sifre": "12345"})
    customer_response = http("/api/Auth/giris", data={"tcKimlikNo": "22222222222", "sifre": "12345"})
    check("admin and customer login", admin_response[0] == customer_response[0] == 200)
    admin, customer = admin_response[1]["token"], customer_response[1]["token"]
    check("legacy statistics via gateway", http("/api/musteriler/Istatistik", admin)[0] == 200)
    for owner, balance in [(2, 10000), (3, 0)]:
        number = "MS" + uuid.uuid4().hex[:16]
        result = http("/api/Hesaplars", admin, {"musteriId": owner, "hesapNo": number, "bakiye": balance,
                                                "hesapTuru": "VADESIZ", "aktifMi": True})
        check("fixture account creation", result[0] == 201)
        accounts.append((int(result[1]["hesapId"]), number))
    number = "MS" + uuid.uuid4().hex[:16]
    new_account = {"musteriId": 2, "hesapNo": number, "bakiye": 0}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        creations = list(pool.map(lambda _: http("/api/Hesaplars", customer, new_account), range(4)))
    accounts.extend((int(result[1]["hesapId"]), number) for result in creations if result[0] == 201)
    check("concurrent duplicate account creation returns one success and three conflicts",
          sorted(result[0] for result in creations) == [201, 409, 409, 409])
    check("duplicate account conflicts have a stable code and generic message",
          all(result[1] == {"code": "account_number_conflict", "error": "Bu hesap numarası zaten kullanılıyor."}
              for result in creations if result[0] == 409))
    check("concurrent account requests persist exactly one row",
          sql(f"SELECT COUNT(*) FROM hesaplar WHERE hesap_no = '{number}'") == "1")
    check("customer can read own history", http("/api/IslemHareketleri/Musteri/2", customer)[0] == 200)
    check("anonymous history is rejected", http("/api/IslemHareketleri/Musteri/2")[0] == 401)
    for name, path in [
        ("another account", f"/api/Hesaplars/{accounts[1][0]}"),
        ("another history", "/api/IslemHareketleri/Musteri/3"),
        ("all accounts", "/api/Hesaplars"),
        ("global transaction volume", "/api/IslemHareketleri/GunlukIslemHacmi"),
    ]:
        check("customer cannot read " + name, http(path, customer)[0] == 403)
    body = {"gonderenId": accounts[0][0], "aliciId": accounts[1][0], "miktar": 123.45, "aciklama": "Microservice acceptance"}
    check("transfer requires JWT", http("/api/Transfer/execute", data=body, key=new_key())[0] == 401)
    check("transfer requires operation key", http("/api/Transfer/execute", customer, body)[0] == 400)
    for path in ["/internal", "/internal/transfers/execute", "/INTERNAL/transfers/execute", "/%69nternal/transfers/execute"]:
        check("gateway blocks " + path, http(path, customer, body, new_key())[0] == 404)
    original_key, _ = transfer(customer, body, "normal")
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        replays = list(pool.map(lambda _: http("/api/Transfer/execute", customer, body, original_key), range(8)))
    check("eight concurrent retries replay original result", all(result[0] == 200 and result[1]["newBalance"] == 9876.55 for result in replays))
    ids = ",".join(str(account[0]) for account in accounts)
    check("one movement after concurrent retries", sql(f"SELECT COUNT(*) FROM islem_hareketleri WHERE gonderen_hesap_id IN ({ids})") == "1")
    sender = http("/api/Hesaplars/" + str(accounts[0][0]), customer)[1]["bakiye"]
    receiver = http("/api/Hesaplars/" + str(accounts[1][0]), admin)[1]["bakiye"]
    check("HTTP transfer conserves both balances", sender == 9876.55 and receiver == 123.45 and sender + receiver == 10000)
    transfer(customer, {**body, "miktar": 124}, "payload-conflict", 409, original_key)
    transfer(customer, {**body, "gonderenId": accounts[1][0], "aliciId": accounts[0][0]}, "ownership", 403)
    transfer(customer, {**body, "miktar": 900000}, "insufficient", 400)
    transfer(customer, {**body, "miktar": 0.001}, "precision", 400)
    control(delay=1500)
    _, delayed = transfer(customer, body, "delay")
    check("account delay reaches caller", delayed[3] >= 1.3)
    control(fail=True)
    failure_key, _ = transfer(customer, body, "dependency-error", 503)
    check("injected error does not save receipt", sql(f"SELECT COUNT(*) FROM transfer_requests WHERE operation_id = '{failure_key}'") == "0")
    control(seconds=-1)
    transfer(customer, body, "recovery", 200, failure_key)
    control(delay=6500)
    timeout_key, _ = transfer(customer, body, "timeout", 504)
    control(seconds=-1)
    transfer(customer, body, "timeout-recovery", 200, timeout_key)
    check("four logical successful transfers in ledger", sql(f"SELECT COUNT(*) FROM islem_hareketleri WHERE gonderen_hesap_id IN ({ids})") == "4")
    for name in ["normal", "delay", "dependency-error", "recovery", "timeout", "timeout-recovery"]:
        trace_checks(name, 1.3 if name == "delay" else 0)
    queries = {
        "http-duration": "count by(service_name) (bank_request_duration_seconds_count)",
        "process-cpu": "count by(service_name) (bank_process_cpu_time_seconds_total)",
        "process-memory": "count by(service_name) (bank_process_memory_bytes)",
    }
    deadline = time.monotonic() + 35
    metrics = {}
    while time.monotonic() < deadline:
        metrics = {name: http("/api/v1/query?" + urlencode({"query": query}), base="http://127.0.0.1:19090")[1]
                   for name, query in queries.items()}
        if all({series["metric"].get("service_name") for series in result["data"]["result"]}
               >= {"bank-gateway", "bank-transfer", "bank-account", "bank-customer", "bank-risk"} for result in metrics.values()):
            break
        time.sleep(2)
    (args.output / "prometheus-queries.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    for name, result in metrics.items():
        labels = {series["metric"].get("service_name") for series in result["data"]["result"]}
        check("five-service metric " + name, labels >= {"bank-gateway", "bank-transfer", "bank-account", "bank-customer", "bank-risk"}, sorted(labels))
    report["passed"] = True
except Exception as error:
    report["passed"] = False
    report["error"] = str(error)
finally:
    control(seconds=-1)
    try:
        if accounts:
            clauses = " OR ".join(f"(hesap_id = {identifier} AND hesap_no = '{number}')" for identifier, number in accounts)
            owned = "SELECT hesap_id FROM hesaplar WHERE " + clauses
            owned_movements = f"SELECT islem_id FROM islem_hareketleri WHERE gonderen_hesap_id IN ({owned}) OR alici_hesap_id IN ({owned})"
            event_ids = sql(f"SELECT event_id FROM risk_outbox WHERE movement_id IN ({owned_movements})").splitlines()
            sql("BEGIN; "
                f"DELETE FROM risk_outbox WHERE movement_id IN ({owned_movements}); "
                f"DELETE FROM islem_hareketleri WHERE gonderen_hesap_id IN ({owned}) OR alici_hesap_id IN ({owned}); "
                f"DELETE FROM hesaplar WHERE {clauses}; COMMIT;")
            if event_ids:
                own_events = ",".join("'" + str(uuid.UUID(identifier)) + "'" for identifier in event_ids)
                sql(f"BEGIN; DELETE FROM risk_masasi WHERE event_id IN ({own_events}); DELETE FROM processed_events WHERE event_id IN ({own_events}); COMMIT;", "risk-db", "bank_risk")
        if keys:
            own_keys = ",".join("'" + str(uuid.UUID(key)) + "'" for key in keys)
            sql(f"DELETE FROM transfer_requests WHERE operation_id IN ({own_keys})")
        report["cleanup"] = "passed"
    except Exception as cleanup_error:
        report["cleanup"] = str(cleanup_error)
        report["passed"] = False
    report["trace_ids"] = trace_ids
    report["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
    (args.output / "acceptance.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"passed": report.get("passed"), "checks": len(checks), "error": report.get("error"), "cleanup": report.get("cleanup")}, ensure_ascii=False))
if not report.get("passed"):
    raise SystemExit(1)
