"""Immutable fit/calibration bundle. This module never reads test X or labels."""
import hashlib
import importlib.metadata
import json
import platform
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np

from experiments.protocol import LOCK, REPO, atomic_json
from ml_data.features import bank_partition, verify_features
from ml_data.prepare import sha256
from ml_models.detectors import ServiceDetector


def utc():
    return datetime.now(timezone.utc).isoformat()


def guard():
    if LOCK.exists():
        raise RuntimeError("Offline model work is refused while an experiment is active")


def new_output(output, source):
    output, source = Path(output).resolve(), Path(source).resolve()
    protected = [source, REPO / "experiments", REPO / "datasets", REPO.parent / "research"]
    if output.exists() or any(output.is_relative_to(root) or root.is_relative_to(output) for root in protected):
        raise ValueError("Use a new output outside source datasets, experiments and research")
    output.mkdir(parents=True)
    return output


def environment():
    packages = [line.split("==")[0] for line in (REPO / "requirements-ml.txt").read_text().splitlines() if "==" in line]
    return {"python": platform.python_version(), "packages": {name: importlib.metadata.version(name) for name in packages}}


def matrix(table):
    return np.column_stack([table[name].to_numpy(zero_copy_only=False) for name in table.column_names])


def fingerprint(values):
    return hashlib.sha256(np.asarray(values, dtype="<f8").tobytes()).hexdigest()


def seal(output, record):
    record["outputs_sha256"] = {file.name: sha256(file) for file in output.iterdir() if file.is_file() and file.name != "manifest.json"}
    atomic_json(output / "manifest.json", record)


def fit_study(features, output, policy_path=None):
    guard()
    features = Path(features).resolve()
    verify_features(features)
    source = json.loads((features / "manifest.json").read_text())
    policy_path = Path(policy_path or Path(__file__).with_name("policy.json"))
    policy = json.loads(policy_path.read_text())
    if source["schema"] != policy["feature_schema"]:
        raise ValueError("Feature contract mismatch")
    if set(source["policy"]["bank_candidate_features"]) != set(policy["scale_floors"]):
        raise ValueError("Model feature policy does not match the allowlist")
    output = new_output(output, features)
    record = {"schema": policy["schema"], "status": "fitting", "created_at_utc": utc(),
        "feature_path": str(features), "feature_manifest_sha256": sha256(features / "manifest.json"),
        "policy": policy, "environment": environment(), "services": [],
        "test_X_read_during_fit": False, "labels_read_during_fit": False, "research_sufficiency_claimed": False}
    atomic_json(output / "manifest.json", record)
    atomic_json(output / "policy.json", policy)
    models, provenance = {}, []
    try:
        for service in source["policy"]["bank_services"]:
            train, train_keys = bank_partition(features, "train", service)
            validation, val_keys = bank_partition(features, "validation", service)
            if set(train_keys["session_id"].to_pylist()) & set(val_keys["session_id"].to_pylist()):
                raise ValueError("Training and validation sessions overlap")
            x, v = matrix(train), matrix(validation)
            if train.column_names != validation.column_names:
                raise ValueError("Feature order mismatch")
            details = []
            for method in policy["methods"]:
                detector = ServiceDetector(method, train.column_names, policy).fit(x).calibrate(v)
                models[(service, method)] = detector
                details.append(detector.metadata())
            record["services"].append({"service": service, "models": details,
                "train_X_sha256": fingerprint(x), "validation_X_sha256": fingerprint(v),
                "training_sessions": sorted(set(train_keys["session_id"].to_pylist())),
                "validation_sessions": sorted(set(val_keys["session_id"].to_pylist()))})
            provenance.extend({**key, "partition": role} for role, keys in (("train", train_keys), ("validation", val_keys)) for key in keys.to_pylist())
        joblib.dump(models, output / "models.joblib", compress=3)
        atomic_json(output / "fit-provenance.json", provenance)
        sources = ["ml_models/__init__.py", "ml_models/detectors.py", "ml_models/study.py", "ml_models/evaluation.py",
            "ml_models/policy.json", "scripts/train_anomaly_models.py", "requirements-ml.txt"]
        with zipfile.ZipFile(output / "model-sources.zip", "w", zipfile.ZIP_DEFLATED) as archive:
            for name in sources:
                data = policy_path.read_bytes() if name == "ml_models/policy.json" else (REPO / name).read_bytes()
                archive.writestr(name, data)
        record["status"], record["frozen_at_utc"] = "frozen", utc()
        seal(output, record)
        return record
    except BaseException as error:
        record["status"], record["error"] = "failed", str(error)
        atomic_json(output / "manifest.json", record)
        raise


def verify_study(path):
    """Verify files without deserializing a Python model."""
    path = Path(path).resolve()
    record = json.loads((path / "manifest.json").read_text())
    if record["status"] != "frozen":
        raise ValueError("Model bundle is not frozen")
    for name, checksum in record["outputs_sha256"].items():
        file = (path / name).resolve()
        if not file.is_relative_to(path) or sha256(file) != checksum:
            raise ValueError("Model checksum mismatch: "+name)
    if record["test_X_read_during_fit"] or record["labels_read_during_fit"]:
        raise ValueError("Held-out data entered fitting")
    provenance = json.loads((path / "fit-provenance.json").read_text())
    train_ids = {row["session_id"] for row in provenance if row["partition"] == "train"}
    validation_ids = {row["session_id"] for row in provenance if row["partition"] == "validation"}
    if train_ids & validation_ids or any(row["partition"] not in {"train", "validation"} for row in provenance):
        raise ValueError("Model provenance crosses allowed roles")
    return {"passed": True, "services": len(record["services"]), "models": sum(len(row["models"]) for row in record["services"]),
        "training_sessions": len(train_ids), "validation_sessions": len(validation_ids)}
