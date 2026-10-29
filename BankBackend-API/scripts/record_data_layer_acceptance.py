import argparse
import json
import sys
import zipfile
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repo.parent / "tmp/research_runtime"))
sys.path.insert(0, str(repo))
import pyarrow.compute as pc
import pyarrow.dataset as ds
from experiments.engine import sql, stack_snapshot, utc, validate
from experiments.protocol import LOCK, atomic_json
from ml_data.prepare import sha256, verify_prepared

parser = argparse.ArgumentParser()
parser.add_argument("--study", type=Path, required=True)
parser.add_argument("--prepared", type=Path, required=True)
args = parser.parse_args()
if LOCK.exists():
    raise SystemExit("Wait for the active experiment before recording acceptance")
study = json.loads((args.study / "study.json").read_text())
prepared = verify_prepared(args.prepared)
manifest = json.loads((args.prepared / "manifest.json").read_text())
reader_archive = repo.parent / "validation/data-layer" / ("reader-"+sha256(args.prepared / "manifest.json")[:12]+".zip")
sources = {}
for name, expected in manifest["adapter_sha256"].items():
    path = repo / "ml_data" / name
    if sha256(path) != expected:
        raise ValueError("Reader source changed since conversion: "+name)
    sources["ml_data/"+name] = path.read_bytes()
if not reader_archive.exists():
    with zipfile.ZipFile(reader_archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        for name, data in sources.items():
            bundle.writestr(name, data)
        bundle.write(repo / "scripts/prepare_ml_data.py", "scripts/prepare_ml_data.py")
        bundle.write(repo / "requirements-data.txt", "requirements-data.txt")
with zipfile.ZipFile(reader_archive) as bundle:
    for name, data in sources.items():
        if bundle.read(name) != data:
            raise ValueError("Reader source archive mismatch")
quality = json.loads((args.prepared / "quality.json").read_text())
source = json.loads((repo.parent / "research/evidence/rcaeval_sample_verification.json").read_text())
expected_metrics = sum(file["rows"]*(len(file["columns"])-1) for case in source["cases"]
    for file in case["files"] if file["url"].endswith("metrics.parquet"))
expected_spans = sum(case["label"]["n_traces"] for case in source["cases"])
actual_metrics = sum(row["metrics"] for row in quality["sessions"] if row["session_id"].startswith("rcaeval:"))
actual_spans = sum(row["spans"] for row in quality["sessions"] if row["session_id"].startswith("rcaeval:"))
tt_statuses_preserved = True
tt_rows = 0
table = ds.dataset(args.prepared / "spans.parquet", format="parquet")
for batch in table.scanner(filter=ds.field("session_id") == "rcaeval:re2tt_ts-order-service_socket_1",
    columns=["status_raw", "error_observed"], batch_size=65536).to_batches():
    if not batch.num_rows:
        continue
    tt_rows += batch.num_rows
    tt_statuses_preserved &= batch.column(1).null_count == batch.num_rows and pc.sum(pc.equal(batch.column(0), "null")).as_py() == batch.num_rows
verified_runs, histogram_scope = [], {}
for entry in study["calibration"]+study["healthy"]:
    run = Path(entry["run_path"])
    verified_runs.append({"path": str(run), **validate(run)})
    services = set()
    with (run / "normalized/metric-points.jsonl").open() as stream:
        for line in stream:
            point = json.loads(line)
            if point["name"] == "bank.request.duration" and point["scope_version"] == "1.1.0":
                if point["unit"] == "s" and .005 in point["distribution"]["explicitBounds"]:
                    services.add(point["service_name"])
    histogram_scope[run.name] = sorted(services)
counts = {
    "account": json.loads(sql("SELECT json_build_object('accounts',(SELECT COUNT(*) FROM hesaplar),'movements',(SELECT COUNT(*) FROM islem_hareketleri),'receipts',(SELECT COUNT(*) FROM transfer_requests),'outbox',(SELECT COUNT(*) FROM risk_outbox))")),
    "customer": json.loads(sql("SELECT json_build_object('customers',COUNT(*),'active_customers',COUNT(*) FILTER(WHERE aktif_mi)) FROM musteriler", "customer-db", "bank_customers")),
    "risk": json.loads(sql("SELECT json_build_object('alerts',(SELECT COUNT(*) FROM risk_masasi),'processed_events',(SELECT COUNT(*) FROM processed_events))", "risk-db", "bank_risk"))}
clean = counts == {"account": {"accounts": 3, "movements": 1, "receipts": 0, "outbox": 0},
    "customer": {"customers": 3, "active_customers": 3}, "risk": {"alerts": 0, "processed_events": 0}}
record = {"recorded_at_utc": utc(), "study_path": str(args.study.resolve()), "study_status": study["status"],
    "prepared_path": str(args.prepared.resolve()), "prepared": prepared,
    "prepared_manifest_sha256": sha256(args.prepared / "manifest.json"),
    "reader_source_archive": {"path": str(reader_archive), "sha256": sha256(reader_archive), "core_sources_match_prepared_manifest": True},
    "rcaeval_source_counts": {"expected_metrics": expected_metrics, "actual_metrics": actual_metrics,
        "expected_spans": expected_spans, "actual_spans": actual_spans},
    "train_ticket_missing_status_preserved_rows": tt_rows, "train_ticket_status_check_passed": bool(tt_statuses_preserved),
    "sessions": verified_runs, "new_histogram_scope_services": histogram_scope, "database_after_cleanup": counts,
    "stack": stack_snapshot(),
    "model_fitted": False, "final_training_sufficiency_claimed": False}
record["passed"] = all((study["status"] == "completed", prepared["passed"], expected_metrics == actual_metrics,
    expected_spans == actual_spans, tt_statuses_preserved, tt_rows == 1204370, clean,
    all(run["integrity_passed"] and run["quality_passed"] for run in verified_runs),
    all(len(services) == 5 for services in histogram_scope.values()),
    all(run["role"] != "train_candidate" or run["source"] == "bank" for run in manifest["sessions"])))
path = repo.parent / "validation/data-layer/acceptance.json"
atomic_json(path, record)
print(json.dumps({"passed": record["passed"], "prepared": prepared, "rcaeval": record["rcaeval_source_counts"], "database": counts}))
raise SystemExit(0 if record["passed"] else 2)
