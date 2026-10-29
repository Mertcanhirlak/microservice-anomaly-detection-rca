"""Admit a complete reserved test batch and evaluate without fitting anything."""
import argparse
import json
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repo))
from experiments.engine import sql, stack_snapshot, utc, validate
from experiments.healthy_holdout import binding
from experiments.healthy_repeats import config_for
from experiments.protocol import LOCK, atomic_json, digest
from ml_data.features import build_features, verify_features
from ml_data.prepare import build, sha256, verify_prepared
from ml_data.repeat_context import audit_contexts
from ml_models.evaluation import evaluate_study, verify_evaluation

parser = argparse.ArgumentParser()
parser.add_argument("--study", type=Path, required=True)
parser.add_argument("--prepared", type=Path, required=True)
parser.add_argument("--features", type=Path, required=True)
parser.add_argument("--evaluation", type=Path, required=True)
parser.add_argument("--report", type=Path, required=True)
args = parser.parse_args()
if LOCK.exists():
    raise SystemExit("Active/interrupted measurement owns the environment")
record = json.loads((args.study / "study.json").read_text())
if record["schema"] != "bank-healthy-holdout/1.0" or record["status"] != "completed" or len(record["sessions"]) != 6 or digest(record["design"]) != record["design_sha256"]:
    raise ValueError("Complete unchanged six-session holdout required")
bundle = Path(record["frozen_model"]["bundle_path"])
if binding(bundle) != record["frozen_model"]:
    raise ValueError("Frozen model binding differs from preregistration")
source_bundle = args.report.with_suffix(".sources.zip")
if any(path.exists() for path in (args.prepared, args.features, args.evaluation, args.report, source_bundle)):
    raise ValueError("All holdout processing outputs must be new")
contexts, runs, run_proof = [], [], []
for expected, item in zip(record["design"], record["sessions"]):
    if any(expected[name] != item[name] for name in expected):
        raise ValueError("Session differs from test preregistration")
    run = Path(item["run_path"])
    checked = validate(run)
    document = json.loads((run / "manifest.json").read_text())
    if document["config"] != config_for(expected, args.study.name) or not checked["integrity_passed"] or not checked["quality_passed"]:
        raise ValueError("Test session configuration/quality/integrity failed")
    if not item["source_matches_preregistration"] or not item["application_lifecycle_unchanged_during_run"]:
        raise ValueError("Measured source/lifecycle checks failed")
    before = json.loads((args.study / f"context-{expected['ordinal']:02d}-before.json").read_text())
    after = json.loads((args.study / f"context-{expected['ordinal']:02d}-after.json").read_text())
    contexts.append((expected, before, after, document))
    runs.append(run)
    run_proof.append({"run_path": str(run), **checked})
context_audit = audit_contexts(contexts, {"bank-account", "bank-customer", "bank-gateway", "bank-risk", "bank-transfer"})
if context_audit["test_lifecycle_groups"] != 3 or context_audit["verified_reused_pairs"] != 3:
    raise ValueError("Test lifecycle groups do not match the reserved design")
prepared = build(args.prepared, repo.parent / "research", selected_bank=runs, include_rcaeval=False)
features = build_features(args.prepared, args.features)
evaluation = evaluate_study(bundle, args.evaluation, args.features)
summary = json.loads((args.evaluation / "evaluation.json").read_text())
info = {row["session_id"]: row for row in prepared["sessions"]}
totals = {}
for method in json.loads((bundle / "manifest.json").read_text())["policy"]["methods"]:
    sessions = [row for row in summary["sessions"] if row["method"] == method]
    aggregate = Counter()
    by_group, services = defaultdict(list), defaultdict(Counter)
    for row in sessions:
        for name in ("total_windows", "decided_windows", "abstained_windows", "false_positive", "true_negative"):
            aggregate[name] += row["system"][name]
        by_group[info[row["session_id"]]["split_group"]].append(row["system"]["false_positive"] > 0)
        for service, counts in row["per_service"].items():
            for name in ("total_windows", "decided_windows", "abstained_windows", "false_positive", "true_negative"):
                services[service][name] += counts[name]
    negative_decisions = aggregate["false_positive"]+aggregate["true_negative"]
    totals[method] = {**dict(aggregate), "false_alarm_fraction_among_decided_negative": aggregate["false_positive"]/negative_decisions if negative_decisions else None,
        "sessions_with_any_alarm": sum(row["system"]["false_positive"] > 0 for row in sessions), "sessions": len(sessions),
        "lifecycle_groups_with_any_alarm": sum(any(alarms) for alarms in by_group.values()), "lifecycle_groups": len(by_group),
        "per_service_counts": {service: dict(counts) for service, counts in services.items()}}
database = {
    "account": json.loads(sql("SELECT json_build_object('accounts',(SELECT COUNT(*) FROM hesaplar),'movements',(SELECT COUNT(*) FROM islem_hareketleri),'receipts',(SELECT COUNT(*) FROM transfer_requests),'outbox',(SELECT COUNT(*) FROM risk_outbox))")),
    "customer": json.loads(sql("SELECT json_build_object('customers',COUNT(*),'active_customers',COUNT(*) FILTER(WHERE aktif_mi)) FROM musteriler", "customer-db", "bank_customers")),
    "risk": json.loads(sql("SELECT json_build_object('alerts',(SELECT COUNT(*) FROM risk_masasi),'processed_events',(SELECT COUNT(*) FROM processed_events))", "risk-db", "bank_risk"))}
clean = database == {"account": {"accounts": 3, "movements": 1, "receipts": 0, "outbox": 0}, "customer": {"customers": 3, "active_customers": 3}, "risk": {"alerts": 0, "processed_events": 0}}
unchanged = binding(bundle) == record["frozen_model"]
proof = {"recorded_at_utc": utc(), "study_path": str(args.study.resolve()), "study_sha256": sha256(args.study / "study.json"),
    "runs": run_proof, "context_audit": context_audit, "prepared": verify_prepared(args.prepared), "features": verify_features(args.features),
    "evaluation": verify_evaluation(args.evaluation), "admission": evaluation["admission"],
    "frozen_model_unchanged": unchanged, "model_refitted": False, "thresholds_changed": False,
    "measured_requests": sum(row["sent_requests"] for row in record["sessions"]),
    "generator_drops": sum(row["generator_drops"] for row in record["sessions"]),
    "totals": totals, "per_session": summary["sessions"], "database_after_cleanup": database,
    "stack": stack_snapshot(), "research_sufficiency_claimed": False,
    "interpretation": "Healthy forward-test false alarms only; technical acceptance is not performance acceptance; windows within sessions/groups are correlated"}
proof["passed"] = all((clean, unchanged, proof["measured_requests"] == 5400, proof["generator_drops"] == 0,
    proof["admission"]["test_sessions"] == 6, proof["admission"]["test_lifecycle_groups"] == 3,
    all(row["sessions"] == 6 and row["lifecycle_groups"] == 3 for row in totals.values())))
args.report.parent.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(source_bundle, "w", zipfile.ZIP_DEFLATED) as archive:
    for name in ("scripts/process_healthy_holdout.py", "experiments/healthy_holdout.py", "ml_models/evaluation.py", "ml_models/heldout.py", "ml_data/repeat_context.py"):
        archive.write(repo / name, name)
proof["processing_sources"] = {"path": str(source_bundle.resolve()), "sha256": sha256(source_bundle)}
atomic_json(args.report, proof)
print(json.dumps({key: proof[key] for key in ("passed", "measured_requests", "evaluation", "admission", "totals", "frozen_model_unchanged")}))
raise SystemExit(0 if proof["passed"] else 2)
