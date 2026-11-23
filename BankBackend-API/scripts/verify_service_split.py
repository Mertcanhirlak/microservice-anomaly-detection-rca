"""Service ownership, authorization and durable risk-delivery acceptance checks."""
import json
import re
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

REPO = Path(__file__).resolve().parents[1]
if any((REPO / "experiments/control" / name).exists() for name in ("experiment.lock", "fault-study.lock")):
    raise SystemExit("An experiment owns the environment; acceptance checks cannot run now.")
OUT = REPO.parent / "validation/service-split"
OUT.mkdir(parents=True, exist_ok=True)
BASE = "http://127.0.0.1:18081"
SERVICE_KEY = "Local-Service-Demo-Key-At-Least-32-Characters"
checks, lifecycle, accounts, keys = [], [], [], []
customer_id = None
tag = uuid.uuid4().hex[:12]
report = {"started_at_utc": datetime.now(timezone.utc).isoformat(), "checks": checks, "service_events": lifecycle}


def check(name, passed, detail=None):
    checks.append({"name": name, "passed": bool(passed), "detail": detail})
    if not passed:
        raise AssertionError(f"{name}: {detail}")


def docker(*args, allow_failure=False):
    result = subprocess.run(["rtk", "proxy", "docker", "compose", "-f", "compose.microservices.yml", *args],
                            cwd=REPO, capture_output=True, text=True)
    if result.returncode and not allow_failure:
        raise RuntimeError(result.stderr)
    return result


def sql(query, service="account-db", database="bank_accounts", user="postgres"):
    return docker("exec", "-T", service, "psql", "-U", user, "-d", database, "-v", "ON_ERROR_STOP=1", "-Atc", query).stdout.strip()


def http(path, token=None, data=None, method=None, key=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if key:
        headers["Idempotency-Key"] = key
    request = Request(BASE + path, data=None if data is None else json.dumps(data).encode(), headers=headers, method=method)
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
        return response.status, body, dict(response.headers)


def internal(service, path, data=None, authorized=True):
    # PostgreSQL's official Alpine image already contains BusyBox wget; no host ports are opened.
    args = ["exec", "-T", "account-db", "wget", "-q", "-O", "-", "--server-response"]
    if authorized:
        args += ["--header", "X-Service-Key: " + SERVICE_KEY]
    if data is not None:
        args += ["--header", "Content-Type: application/json", "--post-data=" + json.dumps(data)]
    result = docker(*args, f"http://{service}:8080/{path}", allow_failure=True)
    statuses = re.findall(r"HTTP/\S+\s+(\d{3})", result.stderr)
    return int(statuses[-1]) if statuses else 0, result.stdout


def service(action, name):
    docker(action, name)
    lifecycle.append({"recorded_at_utc": datetime.now(timezone.utc).isoformat(), "action": action, "service": name})


def wait_for(predicate, name, seconds=45):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            check(name, True)
            return
        time.sleep(1)
    check(name, False, "timeout")


def no_password(value):
    if isinstance(value, dict):
        return not any(key.lower() in {"sifre", "password", "passwordhash"} for key in value) and all(no_password(child) for child in value.values())
    if isinstance(value, list):
        return all(no_password(child) for child in value)
    return True


def send(token, body, key=None):
    key = key or str(uuid.uuid4())
    if key not in keys:
        keys.append(key)
    return key, http("/api/Transfer/execute", token, body, key=key)


try:
    admin = http("/api/Auth/giris", data={"tcKimlikNo": "11111111111", "sifre": "12345"})[1]["token"]
    for path in ["/api/musteriler", "/api/RiskMasasi"]:
        check("JWT required " + path, http(path)[0] == 401)
    check("no customer table in account public schema", sql("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='public' AND table_name IN ('musteriler','risk_masasi')") == "0")
    check("account role cannot access archived customer data", sql("SELECT has_schema_privilege(current_user,'legacy_archive','USAGE')", user="account_app") == "f")
    for service_name, path in [("bank-customer", "internal/customers/2"), ("bank-risk", "internal/risk/summary"), ("bank-account", "internal/accounts/summary")]:
        check("internal key required " + service_name, internal(service_name, path, authorized=False)[0] == 401)
    check("account login controller removed", internal("bank-account", "api/Auth/giris", {"tcKimlikNo": "11111111111", "sifre": "12345"})[0] == 404)
    check("account customer controller removed", internal("bank-account", "api/musteriler")[0] == 404)
    check("account risk controller removed", internal("bank-account", "api/RiskMasasi")[0] == 404)
    tc = "7" + str(uuid.uuid4().int % 10**10).zfill(10)
    customer_input = {"ad": "Split", "soyad": tag, "tcKimlikNo": tc, "sifre": "12345", "rol": "MUSTERI"}
    result = http("/api/musteriler", admin, customer_input)
    check("create customer in customer service", result[0] == 201, result[0])
    customer_id = result[1]["musteriId"]
    check("customer create response has no password", no_password(result[1]))
    check("customer persisted only in customer DB", sql(f"SELECT COUNT(*) FROM musteriler WHERE musteri_id={customer_id} AND soyad='{tag}'", "customer-db", "bank_customers") == "1")
    token = http("/api/Auth/giris", data={"tcKimlikNo": tc, "sifre": "12345"})[1]["token"]
    check("customer cannot list all customers", http("/api/musteriler", token)[0] == 403)
    check("customer cannot read risk desk", http("/api/RiskMasasi", token)[0] == 403)
    check("customer cannot promote own role", http(f"/api/musteriler/{customer_id}/Rol", token, "ADMIN", "PUT")[0] == 403)
    check("admin role JSON contract", http(f"/api/musteriler/{customer_id}/Rol", admin, "MUSTERI", "PUT")[0] == 200)
    customer_input.update({"musteriId": customer_id, "ad": "Updated", "sifre": None})
    check("customer update preserves password when omitted", http(f"/api/musteriler/{customer_id}", admin, customer_input, "PUT")[0] == 204)
    check("login remains valid after profile update", http("/api/Auth/giris", data={"tcKimlikNo": tc, "sifre": "12345"})[0] == 200)
    for owner, balance, suffix in [(customer_id, 100000, "S"), (3, 0, "R")]:
        number = "SP" + tag + suffix
        account = http("/api/Hesaplars", admin, {"musteriId": owner, "hesapNo": number, "bakiye": balance, "hesapTuru": "VADESIZ", "aktifMi": True})
        check("create isolated fixture account", account[0] == 201, account[0])
        accounts.append((account[1]["hesapId"], number, owner))
    source, target = accounts[0][0], accounts[1][0]
    own_account = http(f"/api/Hesaplars/{source}", token)
    check("account name from customer HTTP directory", own_account[0] == 200 and own_account[1]["musteri"]["ad"] == "Updated")
    check("account projection has no password", no_password(own_account[1]))
    check("customer cannot read another account", http(f"/api/Hesaplars/{target}", token)[0] == 403)
    check("customer cannot read another history", http("/api/IslemHareketleri/Musteri/3", token)[0] == 403)
    check("customer cannot withdraw from another account", http(f"/api/Hesaplars/ParaCek?hesapId={target}&miktar=1", token, {})[0] == 403)
    check("customer cannot assign own opening balance", http("/api/Hesaplars", token, {"musteriId": customer_id, "hesapNo": "REJECT"+tag, "bakiye": 100, "hesapTuru": "VADESIZ"})[0] == 403)
    check("metadata update cannot overwrite balance", http(f"/api/Hesaplars/{source}", admin,
        {"hesapId": source, "musteriId": customer_id, "hesapNo": accounts[0][1], "bakiye": 100001, "hesapTuru": "VADESIZ", "aktifMi": True}, "PUT")[0] == 409)
    body = {"gonderenId": source, "aliciId": target, "miktar": 60000, "aciklama": "SPLIT_"+tag}
    key, result = send(token, body)
    check("large transfer passes all five services", result[0] == 200, result[0])
    report["five_service_trace_id"] = next((value for name, value in result[2].items() if name.lower() == "x-trace-id"), None)
    sender_sql = f"SELECT bakiye FROM hesaplar WHERE hesap_id={source}"
    risk_count_sql = f"SELECT COUNT(*) FROM risk_masasi WHERE hesap_id={source}"
    wait_for(lambda: sql(risk_count_sql, "risk-db", "bank_risk") == "1", "committed transfer eventually produces risk alert")
    for _ in range(3):
        check("large transfer retry succeeds", send(token, body, key)[1][0] == 200)
    check("risk alert remains unique after transfer retries", sql(risk_count_sql, "risk-db", "bank_risk") == "1")
    check("transfer applied only once", sql(sender_sql) == "40000.00")
    first_event = json.loads(sql(f"SELECT payload::text FROM risk_outbox WHERE movement_id IN (SELECT islem_id FROM islem_hareketleri WHERE gonderen_hesap_id={source}) ORDER BY created_at LIMIT 1"))
    check("duplicate event delivery accepted", internal("bank-risk", "internal/risk/events", first_event)[0] == 204)
    check("duplicate event creates no second risk", sql(risk_count_sql, "risk-db", "bank_risk") == "1")
    check("same event ID different payload conflicts", internal("bank-risk", "internal/risk/events", {**first_event, "amount": first_event["amount"]+1})[0] == 409)
    stats = http("/api/musteriler/Istatistik", admin)
    check("admin aggregates customer and account HTTP summaries", stats[0] == 200 and stats[1]["toplamRisk"] >= 1)
    check("risk statistics HTTP composition", http("/api/RiskMasasi/istatistikler", admin)[0] == 200)
    service("stop", "bank-risk")
    risk_failure = send(token, {**body, "miktar": 1})[1]
    check("risk unavailable rejects new transfer before debit", risk_failure[0] in {503, 504}, {"status": risk_failure[0]})
    check("risk precheck failure leaves balance unchanged", sql(sender_sql) == "40000.00")
    atm = http(f"/api/Hesaplars/ParaYatir?hesapId={source}&miktar=60001", token, {})
    check("committed ATM movement survives risk outage", atm[0] == 200, atm[0])
    check("risk delivery remains in persistent queue", sql(f"SELECT COUNT(*) FROM risk_outbox WHERE delivered_at IS NULL AND movement_id IN (SELECT islem_id FROM islem_hareketleri WHERE gonderen_hesap_id={source} OR alici_hesap_id={source})") == "1")
    service("start", "bank-risk")
    wait_for(lambda: sql(risk_count_sql, "risk-db", "bank_risk") == "2", "risk recovery delivers committed event exactly once")
    wait_for(lambda: sql(f"SELECT COUNT(*) FROM risk_outbox WHERE delivered_at IS NULL AND movement_id IN (SELECT islem_id FROM islem_hareketleri WHERE gonderen_hesap_id={source} OR alici_hesap_id={source})") == "0", "risk queue drains after recovery")
    service("stop", "bank-customer")
    customer_failure = send(token, {**body, "miktar": 1})[1]
    check("customer unavailable prevents transfer", customer_failure[0] in {503, 504}, {"status": customer_failure[0]})
    check("customer outage leaves balance unchanged", sql(sender_sql) == "100001.00")
    service("start", "bank-customer")
    wait_for(lambda: http("/api/Auth/giris", data={"tcKimlikNo": tc, "sifre": "12345"})[0] == 200, "customer service recovers")
    check("deactivate customer with existing accounts", http(f"/api/musteriler/{customer_id}", admin, method="DELETE")[0] == 204)
    check("deactivation preserves accounts and balance", sql(sender_sql) == "100001.00")
    check("deactivation preserves transaction history", sql(f"SELECT COUNT(*) FROM islem_hareketleri WHERE gonderen_hesap_id={source} OR alici_hesap_id={source}") == "2")
    check("deactivated customer cannot log in", http("/api/Auth/giris", data={"tcKimlikNo": tc, "sifre": "12345"})[0] == 401)
    check("old JWT cannot transfer after deactivation", send(token, {**body, "miktar": 1})[1][0] == 403)
    check("old JWT cannot withdraw after deactivation", http(f"/api/Hesaplars/ParaCek?hesapId={source}&miktar=1", token, {})[0] == 403)
    check("deactivated profile hidden from active list", customer_id not in {profile["musteriId"] for profile in http("/api/musteriler", admin)[1]})
    check("admin can still resolve archived account owner", http(f"/api/Hesaplars/{source}", admin)[1]["musteri"]["ad"] == "Updated")
    report["passed"] = True
except Exception as error:
    report["passed"] = False
    report["error"] = str(error)
finally:
    try:
        docker("start", "bank-risk", "bank-customer")
        if accounts:
            clauses = " OR ".join(f"(hesap_id={identifier} AND hesap_no='{number}')" for identifier, number, _ in accounts)
            owned = "SELECT hesap_id FROM hesaplar WHERE " + clauses
            movements = f"SELECT islem_id FROM islem_hareketleri WHERE gonderen_hesap_id IN ({owned}) OR alici_hesap_id IN ({owned})"
            events = sql(f"SELECT event_id FROM risk_outbox WHERE movement_id IN ({movements})").splitlines()
            sql(f"BEGIN; DELETE FROM risk_outbox WHERE movement_id IN ({movements}); DELETE FROM islem_hareketleri WHERE islem_id IN ({movements}); DELETE FROM hesaplar WHERE {clauses}; COMMIT;")
            if events:
                event_list = ",".join("'"+str(uuid.UUID(event))+"'" for event in events)
                sql(f"BEGIN; DELETE FROM risk_masasi WHERE event_id IN ({event_list}); DELETE FROM processed_events WHERE event_id IN ({event_list}); COMMIT;", "risk-db", "bank_risk")
        if keys:
            key_list = ",".join("'"+str(uuid.UUID(key))+"'" for key in keys)
            sql(f"DELETE FROM transfer_requests WHERE operation_id IN ({key_list})")
        if customer_id is not None:
            sql(f"DELETE FROM musteriler WHERE musteri_id={int(customer_id)} AND soyad='{tag}'", "customer-db", "bank_customers")
            docker("exec", "-T", "redis", "redis-cli", "DEL", "customer:active-list")
        report["cleanup"] = "passed"
    except Exception as cleanup_error:
        report["passed"] = False
        report["cleanup"] = str(cleanup_error)
    report["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
    (OUT / "service-ownership-acceptance.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"passed": report.get("passed"), "checks": len(checks), "error": report.get("error"), "cleanup": report.get("cleanup")}, ensure_ascii=False))
if not report.get("passed"):
    raise SystemExit(1)
