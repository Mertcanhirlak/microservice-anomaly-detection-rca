import argparse
import json
import sys
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repo.parent / "tmp/research_runtime"))
sys.path.insert(0, str(repo))
import pyarrow.parquet as pq
from experiments.engine import sql, stack_snapshot, utc, validate
from experiments.protocol import LOCK, atomic_json
from ml_data.features import bank_partition, verify_features
from ml_data.prepare import sha256, verify_prepared

parser = argparse.ArgumentParser()
parser.add_argument("--study", type=Path, required=True)
parser.add_argument("--prepared", type=Path, required=True)
parser.add_argument("--features", type=Path, required=True)
args = parser.parse_args()
if LOCK.exists():
    raise SystemExit("An experiment is active")
study = json.loads((args.study / "study.json").read_text())
prepared = verify_prepared(args.prepared)
verified = verify_features(args.features)
manifest = json.loads((args.features / "manifest.json").read_text())
source = json.loads((args.prepared / "manifest.json").read_text())
incidents = {row["session_id"]: row for row in (json.loads(line) for line in (args.prepared / "incidents.jsonl").read_text().splitlines())}
source_by_id = {row["session_id"]: row for row in source["sessions"]}
readiness = json.loads((args.features / "readiness.json").read_text())
windows = pq.read_table(args.features / "windows.parquet").to_pylist()
training_ids = {row["session_id"] for row in source["sessions"] if row["source"] == "bank" and row["role"] == "train_candidate"}
new_runs = [{"path": item["run_path"], **validate(Path(item["run_path"]))} for item in study["sessions"]]
partition_proof = []
for service in manifest["policy"]["bank_services"]:
    matrix, keys = bank_partition(args.features, "train", service)
    partition_proof.append({"service": service, "rows": matrix.num_rows, "columns": matrix.column_names,
        "train_ids_only": set(keys["session_id"].to_pylist()) <= training_ids,
        "numeric_allowlist_only": matrix.column_names == manifest["policy"]["bank_candidate_features"]})
held_out = []
for partition in ("validation", "test"):
    matrix, keys = bank_partition(args.features, partition, "bank-account")
    held_out.append({"partition": partition, "rows": matrix.num_rows,
        "no_train_ids": not bool(set(keys["session_id"].to_pylist()) & training_ids)})
fitting_violations = []
for row in windows:
    if not row["eligible_for_unsupervised_fitting"]:
        continue
    info, label = source_by_id[row["session_id"]], incidents[row["session_id"]]
    end = info["end_unix_ns"] if info["source"] == "bank" else label["inject_start_unix_ns"]
    if row["partition"] != "train" or row["asof_unix_ns"] >= end or not row["history_ready"]:
        fitting_violations.append([row["session_id"], row["window_index"]])
history_violations = 0
for batch in pq.ParquetFile(args.features / "features.parquet").iter_batches(columns=["feature", "last_used_unix_ns", "asof_unix_ns"]):
    for name, used, asof in zip(*(column.to_pylist() for column in batch.columns)):
        history_violations += name.startswith("history_") and used is not None and used > asof-manifest["policy"]["window_seconds"]*1_000_000_000
counts = {
    "account": json.loads(sql("SELECT json_build_object('accounts',(SELECT COUNT(*) FROM hesaplar),'movements',(SELECT COUNT(*) FROM islem_hareketleri),'receipts',(SELECT COUNT(*) FROM transfer_requests),'outbox',(SELECT COUNT(*) FROM risk_outbox))")),
    "customer": json.loads(sql("SELECT json_build_object('customers',COUNT(*),'active_customers',COUNT(*) FILTER(WHERE aktif_mi)) FROM musteriler", "customer-db", "bank_customers")),
    "risk": json.loads(sql("SELECT json_build_object('alerts',(SELECT COUNT(*) FROM risk_masasi),'processed_events',(SELECT COUNT(*) FROM processed_events))", "risk-db", "bank_risk"))}
clean = counts == {"account": {"accounts": 3, "movements": 1, "receipts": 0, "outbox": 0}, "customer": {"customers": 3, "active_customers": 3}, "risk": {"alerts": 0, "processed_events": 0}}
record = {"recorded_at_utc": utc(), "study_path": str(args.study.resolve()), "study_status": study["status"],
    "prepared": prepared, "features": verified, "feature_manifest_sha256": sha256(args.features / "manifest.json"),
    "sessions": new_runs, "training_loader": partition_proof, "held_out_loader": held_out,
    "fitting_window_violations": fitting_violations, "previous_history_violations": history_violations,
    "readiness": readiness, "database_after_cleanup": counts, "stack": stack_snapshot(),
    "model_fitted": False, "research_sufficiency_claimed": False}
record["passed"] = all((study["status"] == "completed", prepared["passed"], verified["passed"], clean,
    all(row["integrity_passed"] and row["quality_passed"] for row in new_runs),
    not fitting_violations, history_violations == 0,
    all(row["numeric_allowlist_only"] and row["train_ids_only"] and row["rows"] >= manifest["policy"]["minimum_prototype_training_windows_per_service"] for row in partition_proof),
    all(row["no_train_ids"] and row["rows"] > 0 for row in held_out)))
atomic_json(repo.parent / "validation/feature-layer/acceptance.json", record)
print(json.dumps({"passed": record["passed"], "features": verified, "train_rows_by_service": {row["service"]: row["rows"] for row in partition_proof},
    "database": counts}))
raise SystemExit(0 if record["passed"] else 2)
