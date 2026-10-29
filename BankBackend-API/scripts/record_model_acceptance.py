"""Read-only checks on frozen model/test artifacts; writes a separate proof."""
import argparse
import json
import sys
import zipfile
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repo))
import joblib
import numpy as np
import pyarrow.parquet as pq
from experiments.protocol import atomic_json
from ml_data.features import bank_partition, verify_features
from ml_data.prepare import sha256
from ml_models.evaluation import identity, summarize, verify_evaluation
from ml_models.study import fingerprint, guard, matrix, utc, verify_study

parser = argparse.ArgumentParser()
parser.add_argument("--bundle", type=Path, required=True)
parser.add_argument("--evaluation", type=Path, required=True)
parser.add_argument("--output", type=Path, default=repo.parent / "validation/model-layer/acceptance.json")
args = parser.parse_args()
guard()
model_check, evaluation_check = verify_study(args.bundle), verify_evaluation(args.evaluation)
manifest = json.loads((args.bundle / "manifest.json").read_text())
feature_path = Path(manifest["feature_path"])
features = verify_features(feature_path)
source = json.loads((feature_path / "manifest.json").read_text())
models = joblib.load(args.bundle / "models.joblib")
provenance = json.loads((args.bundle / "fit-provenance.json").read_text())
windows = pq.read_table(feature_path / "windows.parquet").to_pylist()
window_index = {identity(row): row for row in windows if row["source"] == "bank"}
violations = []
train_proof = []
for service in manifest["services"]:
    matrices = {}
    for partition in ("train", "validation"):
        x, keys = bank_partition(feature_path, partition, service["service"])
        matrices[partition] = matrix(x)
        field = "train_X_sha256" if partition == "train" else "validation_X_sha256"
        if fingerprint(matrices[partition]) != service[field]:
            violations.append("input fingerprint: "+service["service"])
        if {identity(row) for row in keys.to_pylist()} != {identity(row) for row in provenance if row["service"] == service["service"] and row["partition"] == partition}:
            violations.append("fit provenance keys: "+service["service"])
    for row in service["models"]:
        model = models[(service["service"], row["method"])]
        if model.metadata() != row or model.threshold != float(model.score(matrices["validation"]).max()):
            violations.append("model/threshold metadata: "+service["service"])
    train_proof.append({"service": service["service"], "train_rows": len(matrices["train"]),
        "validation_rows": len(matrices["validation"]), "numeric_columns": source["policy"]["bank_candidate_features"]})
for row in provenance:
    original = window_index[identity(row)]
    if original["partition"] != row["partition"] or (row["partition"] == "train" and not original["eligible_for_bank_fitting"]):
        violations.append("fitting role/eligibility")
predictions = json.loads((args.evaluation / "predictions.json").read_text())
test_ids = {row["session_id"] for row in predictions}
if test_ids & {row["session_id"] for row in provenance}:
    violations.append("test/train-validation overlap")
expected = {(identity(row), method) for row in windows if row["source"] == "bank" and row["partition"] == "test" for method in manifest["policy"]["methods"]}
actual = {(identity(row), row["method"]) for row in predictions}
if actual != expected or len(actual) != len(predictions):
    violations.append("prediction key coverage/duplicates")
for row in predictions:
    eligible = window_index[identity(row)]["eligible_for_bank_scoring"]
    if eligible != (row["alarm"] is not None) or (eligible and not np.isfinite(row["score"])):
        violations.append("abstention/finite score")
labels = [json.loads(line) for line in (feature_path / "evaluation-labels.jsonl").read_text().splitlines()]
labels = [row for row in labels if row["partition"] == "test" and row["service"] in source["policy"]["bank_services"]]
summary = json.loads((args.evaluation / "evaluation.json").read_text())
if summarize(predictions, labels, source["policy"]["bank_services"]) != summary:
    violations.append("evaluation summary is not reproducible")
with zipfile.ZipFile(args.bundle / "model-sources.zip") as archive:
    source_matches = all((repo / name).read_bytes() == archive.read(name) for name in archive.namelist())
if not source_matches:
    violations.append("current model sources differ from frozen source archive")
record = {"recorded_at_utc": utc(), "passed": not violations, "violations": violations,
    "model": model_check, "evaluation": evaluation_check, "features": features,
    "frozen_manifest_sha256": sha256(args.bundle / "manifest.json"), "training_loader": train_proof,
    "test_sessions": len(test_ids), "sources_match_frozen_bundle": source_matches,
    "model_policy_changed_after_test": False, "research_sufficiency_claimed": False,
    "summary": summary}
atomic_json(args.output, record)
print(json.dumps({key: record[key] for key in ("passed", "violations", "model", "evaluation", "test_sessions")}))
raise SystemExit(0 if record["passed"] else 2)
