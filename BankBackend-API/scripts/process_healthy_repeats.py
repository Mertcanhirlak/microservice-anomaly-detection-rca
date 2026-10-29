"""Process only the new healthy study, then freeze models without opening test data."""
import argparse
import json
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repo))
import numpy as np
import pyarrow.parquet as pq
from experiments.engine import sql, stack_snapshot, utc, validate
from experiments.healthy_repeats import config_for
from experiments.protocol import LOCK, atomic_json, digest
from ml_data.features import bank_partition, build_features, verify_features
from ml_data.prepare import build, sha256, verify_prepared
from ml_data.repeat_context import audit_contexts
from ml_models.study import fit_study, verify_study

parser = argparse.ArgumentParser()
parser.add_argument("--study", type=Path, required=True)
parser.add_argument("--prepared", type=Path, required=True)
parser.add_argument("--features", type=Path, required=True)
parser.add_argument("--model", type=Path, required=True)
parser.add_argument("--report", type=Path, required=True)
args = parser.parse_args()
if LOCK.exists():
    raise SystemExit("An active/interrupted experiment owns the environment")
record = json.loads((args.study / "study.json").read_text())
if record["status"] != "completed" or len(record["sessions"]) != 12 or digest(record["design"]) != record["design_sha256"]:
    raise ValueError("Only the complete preregistered twelve-session study may be processed")
if any(path.exists() for path in (args.prepared, args.features, args.model, args.report)):
    raise ValueError("All analysis/model output paths must be new")
runs = []
run_proof = []
groups = defaultdict(set)
contexts = []
for expected, item in zip(record["design"], record["sessions"]):
    if any(expected[name] != item[name] for name in expected):
        raise ValueError("Observed study session differs from design")
    run = Path(item["run_path"])
    checked = validate(run)
    document = json.loads((run / "manifest.json").read_text())
    if document["config"] != config_for(expected, args.study.name) or not checked["integrity_passed"] or not checked["quality_passed"]:
        raise ValueError("Study session quality/integrity/config mismatch")
    if not item["source_matches_preregistration"] or not item["application_lifecycle_unchanged_during_run"]:
        raise ValueError("Source or process lifecycle check failed")
    groups[document["config"]["lifecycle_group"]].add(document["config"]["partition"])
    runs.append(run)
    run_proof.append({"run_path": str(run), **checked})
    before = json.loads((args.study / f"context-{expected['ordinal']:02d}-before.json").read_text())
    after = json.loads((args.study / f"context-{expected['ordinal']:02d}-after.json").read_text())
    contexts.append((expected, before, after, document))
if len(groups) != 6 or any(len(roles) != 1 for roles in groups.values()):
    raise ValueError("Application lifecycle crosses training/validation roles")
context_audit = audit_contexts(contexts, {"bank-account", "bank-customer", "bank-gateway", "bank-risk", "bank-transfer"})
if context_audit["observed_lifecycle_groups"] != 6 or context_audit["verified_reused_pairs"] != 6:
    raise ValueError("Observed process groups do not match the twelve-session design")
prepared = build(args.prepared, repo.parent / "research", selected_bank=runs, include_rcaeval=False)
features = build_features(args.prepared, args.features)
model = fit_study(args.features, args.model)
matrix_rows = pq.read_table(args.features / "bank-matrix.parquet").to_pylist()
windows = pq.read_table(args.features / "windows.parquet").to_pylist()
window_lookup = {(row["session_id"], row["service"], row["window_index"]): row for row in windows}
session_info = {row["session_id"]: row for row in prepared["sessions"]}
by_service_session = defaultdict(list)
for row in matrix_rows:
    by_service_session[(row["service"], row["session_id"])].append(row)
summaries = []
for (service, session), rows in sorted(by_service_session.items()):
    info = session_info[session]
    summaries.append({"service": service, "session_id": session, "role": info["role"],
        "lifecycle_group": info["split_group"], "condition": info["config"]["lifecycle_condition"],
        "rps": info["config"]["traffic"][0]["rps"], "windows": len(rows),
        "scoring_eligible": sum(window_lookup[(session, service, row["window_index"])]["eligible_for_bank_scoring"] for row in rows),
        "fitting_eligible": sum(window_lookup[(session, service, row["window_index"])]["eligible_for_bank_fitting"] for row in rows),
        "features": {name: {"observed_windows": sum(row[name] is not None for row in rows),
            "min": min((row[name] for row in rows if row[name] is not None), default=None),
            "median": float(np.median([row[name] for row in rows if row[name] is not None])) if any(row[name] is not None for row in rows) else None,
            "max": max((row[name] for row in rows if row[name] is not None), default=None)}
            for name in features["policy"]["bank_candidate_features"]}})
proof = []
for service in features["policy"]["bank_services"]:
    row = {"service": service}
    for partition in ("train", "validation"):
        x, keys = bank_partition(args.features, partition, service)
        row[partition+"_rows"] = x.num_rows
        row[partition+"_sessions"] = len(set(keys["session_id"].to_pylist()))
    proof.append(row)
counts = {
    "account": json.loads(sql("SELECT json_build_object('accounts',(SELECT COUNT(*) FROM hesaplar),'movements',(SELECT COUNT(*) FROM islem_hareketleri),'receipts',(SELECT COUNT(*) FROM transfer_requests),'outbox',(SELECT COUNT(*) FROM risk_outbox))")),
    "customer": json.loads(sql("SELECT json_build_object('customers',COUNT(*),'active_customers',COUNT(*) FILTER(WHERE aktif_mi)) FROM musteriler", "customer-db", "bank_customers")),
    "risk": json.loads(sql("SELECT json_build_object('alerts',(SELECT COUNT(*) FROM risk_masasi),'processed_events',(SELECT COUNT(*) FROM processed_events))", "risk-db", "bank_risk"))}
clean = counts == {"account": {"accounts": 3, "movements": 1, "receipts": 0, "outbox": 0}, "customer": {"customers": 3, "active_customers": 3}, "risk": {"alerts": 0, "processed_events": 0}}
result = {"recorded_at_utc": utc(), "study": str(args.study.resolve()), "study_sha256": sha256(args.study / "study.json"),
    "prepared": verify_prepared(args.prepared), "features": verify_features(args.features), "models": verify_study(args.model),
    "runs": run_proof, "context_audit": context_audit, "sessions": len(prepared["sessions"]), "lifecycle_groups": len(groups),
    "training_lifecycle_groups": sum(roles == {"train_candidate"} for roles in groups.values()),
    "validation_lifecycle_groups": sum(roles == {"validation"} for roles in groups.values()),
    "measured_requests": sum(item["sent_requests"] for item in record["sessions"]),
    "generator_drops": sum(item["generator_drops"] for item in record["sessions"]), "loader": proof,
    "window_coverage": dict(Counter("eligible" if row["eligible_for_bank_scoring"] else "abstain" for row in windows)),
    "per_session_features": summaries, "database_after_cleanup": counts, "stack": stack_snapshot(),
    "models_frozen_without_test": True, "test_sessions_in_artifact": sum(row["role"] == "test" for row in prepared["sessions"]),
    "frozen_model_manifest_sha256": sha256(args.model / "manifest.json"), "research_sufficiency_claimed": False,
    "interpretation": "Calibration/training summaries only; no new generalization/FPR claim until fresh held-out testing"}
result["passed"] = all((clean, result["prepared"]["passed"], result["features"]["passed"], result["models"]["passed"],
    result["test_sessions_in_artifact"] == 0, result["measured_requests"] == 10800,
    result["generator_drops"] == 0, all(row["train_sessions"] == 6 and row["validation_sessions"] == 6 for row in proof)))
args.report.parent.mkdir(parents=True, exist_ok=True)
source_bundle = args.report.with_suffix(".sources.zip")
if source_bundle.exists():
    raise ValueError("Processing source archive already exists")
source_files = ["scripts/process_healthy_repeats.py", "ml_data/repeat_context.py"]
with zipfile.ZipFile(source_bundle, "w", zipfile.ZIP_DEFLATED) as archive:
    for name in source_files:
        archive.write(repo / name, name)
result["processing_sources"] = {"path": str(source_bundle.resolve()), "sha256": sha256(source_bundle)}
atomic_json(args.report, result)
print(json.dumps({key: result[key] for key in ("passed", "sessions", "lifecycle_groups", "measured_requests", "window_coverage", "loader", "test_sessions_in_artifact")}))
raise SystemExit(0 if result["passed"] else 2)
