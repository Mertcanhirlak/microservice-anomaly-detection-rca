"""Gather stage evidence; no traffic, mutations, or source-run modifications."""
import hashlib
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.engine import sql, stack_snapshot, utc, validate
from experiments.protocol import CONTROL, LOCK, REPO, RUNS, SERVICES, atomic_json

if LOCK.exists():
    raise SystemExit("Acceptance capture refused while an experiment is active")
output = REPO.parent / "validation/experiment-pipeline"
sessions = []
for run in sorted(RUNS.iterdir()):
    if not (run / "seal.json").exists():
        continue
    manifest = json.loads((run / "manifest.json").read_text())
    quality = json.loads((run / "quality.json").read_text())
    sessions.append({"path": str(run), "run_id": manifest["run_id"], "name": manifest["config"]["name"],
        "plan_sha256": manifest["plan_sha256"], "status": manifest["status"], "validation": validate(run),
        "measured_requests": quality["measured_requests"], "http_status_counts": quality["http_status_counts"],
        "trace_root_coverage": quality["trace_root_coverage"], "generator_drops": quality["generator_drops"],
        "latency_ms": quality["latency_ms"], "spans": quality["unique_spans"], "metric_points": quality["unique_metric_points"],
        "cleanup": manifest.get("cleanup"), "execution_error": manifest.get("execution_error"),
        "service_images": {name: manifest.get("stack_before", {}).get(name, {}).get("image_id") for name in sorted(SERVICES)}})
pilots = {name: [item for item in sessions if item["name"] == name and item["validation"]["quality_passed"]][-1]
    for name in ("pilot-healthy", "pilot-account-delay", "pilot-transfer-error", "probe-variable-traffic")}
same_plan = len({pilots[name]["plan_sha256"] for name in ("pilot-healthy", "pilot-account-delay", "pilot-transfer-error")}) == 1
same_images = all(item["service_images"] == pilots["pilot-healthy"]["service_images"] for item in pilots.values())
counts = {
    "account": json.loads(sql("SELECT json_build_object('accounts',(SELECT COUNT(*) FROM hesaplar),'movements',(SELECT COUNT(*) FROM islem_hareketleri),'receipts',(SELECT COUNT(*) FROM transfer_requests),'outbox',(SELECT COUNT(*) FROM risk_outbox),'test_schemas',(SELECT COUNT(*) FROM information_schema.schemata WHERE schema_name LIKE 'baseline_test_%'))")),
    "customer": json.loads(sql("SELECT json_build_object('customers',COUNT(*),'active_customers',COUNT(*) FILTER(WHERE aktif_mi)) FROM musteriler", "customer-db", "bank_customers")),
    "risk": json.loads(sql("SELECT json_build_object('alerts',(SELECT COUNT(*) FROM risk_masasi),'processed_events',(SELECT COUNT(*) FROM processed_events))", "risk-db", "bank_risk"))}
fixtures_clean = counts == {"account": {"accounts": 3, "movements": 1, "receipts": 0, "outbox": 0, "test_schemas": 0},
    "customer": {"customers": 3, "active_customers": 3}, "risk": {"alerts": 0, "processed_events": 0}}
proofs = {name: json.loads((output / (name+".json")).read_text()) for name in ("active-run-guard", "crash-recovery", "persistence")}
cancelled = [item for item in sessions if item["status"] == "aborted"]
cancel_ok = bool(cancelled) and all(item["validation"]["integrity_passed"] and not item["validation"]["quality_passed"] and item["cleanup"]["passed"] for item in cancelled)
test_root = REPO.parent / "validation/service-split"
trx = ET.parse(test_root / "service-split-tests.trx").getroot()
ns = {"t": "http://microsoft.com/schemas/VisualStudio/TeamTest/2010"}
test_counts = trx.find("t:ResultSummary/t:Counters", ns).attrib
http_tests = {name: json.loads((test_root / name).read_text()) for name in ("acceptance.json", "service-ownership-acceptance.json")}
http_summary = {name: {"passed": bool(document.get("passed")), "checks": len(document.get("checks", []))} for name, document in http_tests.items()}
controls = {path.name: json.loads(path.read_text(encoding="utf-8-sig")) for path in CONTROL.glob("*-fault.json")}
inactive = all(not item.get("fail") and item.get("delayMs", 0) == 0 for item in controls.values())
record = {"recorded_at_utc": utc(), "sessions": sessions, "three_pilots_have_same_request_plan": same_plan,
    "all_pilots_have_same_application_images": same_images, "database_after_cleanup": counts,
    "database_matches_initial_seed": fixtures_clean, "cancellation_recorded_invalid_and_cleaned": cancel_ok,
    "proof_results": {name: proof["passed"] for name, proof in proofs.items()}, "dotnet_tests": test_counts,
    "http_regression": http_summary, "controls_inactive": inactive, "lock_absent": not LOCK.exists(),
    "stack": stack_snapshot(), "ml_training_completed": False,
    "note": "Short engineering pilots only. Generator bug fixes changed some source hashes; each run records its own source. Equal plans/images do not establish statistically repeatable performance or ML accuracy."}
record["passed"] = all((same_plan, same_images, fixtures_clean, cancel_ok, inactive,
    all(proof["passed"] for proof in proofs.values()), all(item["validation"]["integrity_passed"] for item in sessions),
    int(test_counts["failed"]) == 0, int(test_counts["notExecuted"]) == 0, all(item["passed"] for item in http_summary.values())))
atomic_json(output / "acceptance.json", record)
print(json.dumps({"passed": record["passed"], "sessions": len(sessions), "database": counts, "dotnet": test_counts, "http": http_summary}))
raise SystemExit(0 if record["passed"] else 2)
