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

REPO = Path(__file__).resolve().parents[1]
if (REPO / "experiments/control/experiment.lock").exists():
    raise SystemExit("An experiment owns the environment; acceptance checks cannot run now.")
parser = argparse.ArgumentParser()
parser.add_argument("--output", type=Path, default=REPO.parent / "validation/service-split")
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=True)
BASE = "http://127.0.0.1:18081"
checks, accounts, keys, events, trace_ids = [], [], [], [], {}
report = {"started_at_utc": datetime.now(timezone.utc).isoformat(), "checks": checks, "fault_events": events}


def check(name, condition, detail=None):
    checks.append({"name": name, "passed": bool(condition), "detail": detail})
    if not condition:
        raise AssertionError(f"{name}: {detail}")


def http(path, token=None, data=None, key=None, base=BASE):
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
        response = urlopen(request, timeout=20)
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


def get_trace(trace_id):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        result = http("/api/traces/" + trace_id, base="http://127.0.0.1:16686")
        if result[0] == 200 and result[1].get("data") and len(result[1]["data"][0].get("processes", {})) >= 5:
            return result[1]
        time.sleep(1)
    raise AssertionError("Trace export did not complete: " + trace_id)


def trace_checks(name, minimum_account_seconds=0):
    document = get_trace(trace_ids[name])
    (args.output / (name + "-trace.json")).write_text(json.dumps(document, indent=2), encoding="utf-8")
    trace = document["data"][0]
    spans = {span["spanID"]: span for span in trace["spans"]}
    services = {pid: process["serviceName"] for pid, process in trace["processes"].items()}
    check(name + " five services", set(services.values()) >= {"bank-gateway", "bank-transfer", "bank-account", "bank-customer", "bank-risk"})
    account_servers = [span for span in spans.values() if services[span["processID"]] == "bank-account"
                       and any(tag["key"] == "span.kind" and tag["value"] == "server" for tag in span["tags"])]
    check(name + " account server span", bool(account_servers))
    server = max(account_servers, key=lambda span: span["duration"])
    ancestors, cursor = set(), server
    seen = set()
    while cursor["spanID"] not in seen:
        seen.add(cursor["spanID"])
        ancestors.add(services[cursor["processID"]])
        parent = next((ref["spanID"] for ref in cursor.get("references", []) if ref["refType"] == "CHILD_OF"), None)
        if parent not in spans:
            break
        cursor = spans[parent]
    check(name + " cross-service ancestry", ancestors >= {"bank-gateway", "bank-transfer", "bank-account"}, sorted(ancestors))
    if minimum_account_seconds:
        check(name + " account delay in trace", server["duration"] >= minimum_account_seconds * 1_000_000,
              {"account_duration_microseconds": server["duration"]})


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
