"""Collect the already reserved healthy forward tests against one frozen bundle."""
import json
from datetime import datetime, timezone
from pathlib import Path

from experiments.healthy_repeats import config_for, execute_study
from experiments.protocol import LOCK, REPO, atomic_json, build_plan, digest, load_config
from experiments.engine import utc


def reserved_design(reservation):
    rates = reservation["rates_by_lifecycle"]
    seeds = reservation["seeds"]
    if rates != [[1, 4], [4, 10], [10, 1]] or len(seeds) != 6 or len(set(seeds)) != 6 or reservation["condition_order"] != ["fresh", "reused"]:
        raise ValueError("The reserved six-session healthy design is required")
    return [{"ordinal": 2*block+position+1, "block": block+1, "role": "test", "rps": rate,
        "condition": "fresh" if position == 0 else "reused", "seed": seeds[2*block+position],
        "purpose": "healthy_forward_holdout_v1"}
        for block, pair in enumerate(rates) for position, rate in enumerate(pair)]


def binding(bundle):
    from ml_data.prepare import sha256
    from ml_models.study import verify_study
    bundle = Path(bundle).resolve()
    verify_study(bundle)
    model = json.loads((bundle / "manifest.json").read_text())
    feature_path = Path(model["feature_path"])
    if sha256(feature_path / "manifest.json") != model["feature_manifest_sha256"]:
        raise ValueError("Fitted features changed")
    return {"bundle_path": str(bundle), "manifest_sha256": sha256(bundle / "manifest.json"),
        "models_sha256": sha256(bundle / "models.joblib"), "frozen_at_utc": model["frozen_at_utc"],
        "training_feature_manifest_sha256": model["feature_manifest_sha256"]}


def create_holdout(reference, bundle):
    from ml_data.prepare import sha256
    if LOCK.exists():
        raise RuntimeError("Another active/interrupted experiment owns the environment")
    reference = Path(reference).resolve()
    original = json.loads((reference / "study.json").read_text())
    if original["status"] != "completed" or len(original["sessions"]) != 12:
        raise ValueError("A completed twelve-session reference study is required")
    bound = binding(bundle)
    model = json.loads((Path(bundle) / "manifest.json").read_text())
    feature = json.loads((Path(model["feature_path"]) / "manifest.json").read_text())
    prepared = json.loads((Path(feature["prepared_path"]) / "manifest.json").read_text())
    if {str(Path(row["source_path"]).resolve()) for row in prepared["sessions"]} != {str(Path(row["run_path"]).resolve()) for row in original["sessions"]}:
        raise ValueError("Model inputs do not match the reference study")
    path = REPO / "experiments/studies" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-healthy-holdout")
    path.mkdir(parents=True, exist_ok=False)
    rows = reserved_design(original["policy"]["reserved_healthy_test"])
    for row in rows:
        file = path / f"session-{row['ordinal']:02d}.json"
        atomic_json(file, config_for(row, path.name))
        row["config_path"] = str(file)
        row["plan_sha256"] = digest(build_plan(load_config(file)))
    record = {"schema": "bank-healthy-holdout/1.0", "status": "planned", "created_at_utc": utc(),
        "reference_study": str(reference), "reference_study_sha256": sha256(reference / "study.json"),
        "frozen_model": bound, "design": rows, "design_sha256": digest(rows), "sessions": [],
        "policy": {"warmup_seconds": 90, "measurement_seconds": 180, "traffic_seconds": 1620,
            "measured_requests_expected": 5400, "all_requests_with_warmup_expected": 8100,
            "model_refit": False, "threshold_changes": False, "test_sessions": 6, "lifecycle_groups": 3,
            "metrics": "service/system false alarms, any alarm by session/lifecycle, coverage; no adjacent-window confidence intervals",
            "performance_gate": "report all outcomes; technical integrity passing is not model performance passing",
            "stop": "first quality/source/image/lifecycle failure; preserve, no retry or omission",
            "research_sufficiency_claimed": False}}
    atomic_json(path / "study.json", record)
    return path


def run_holdout(path):
    from ml_data.prepare import sha256
    path = Path(path).resolve()
    record = json.loads((path / "study.json").read_text())
    if record["schema"] != "bank-healthy-holdout/1.0" or binding(record["frozen_model"]["bundle_path"]) != record["frozen_model"]:
        raise ValueError("Frozen model binding changed before collection")
    if sha256(Path(record["reference_study"]) / "study.json") != record["reference_study_sha256"]:
        raise ValueError("Reference study changed")
    expected = reserved_design(json.loads((Path(record["reference_study"]) / "study.json").read_text())["policy"]["reserved_healthy_test"])
    if [{name: row[name] for name in expected[0]} for row in record["design"]] != expected:
        raise ValueError("Holdout design differs from the previously reserved test")
    result = execute_study(path)
    if binding(record["frozen_model"]["bundle_path"]) != record["frozen_model"]:
        result.update(status="failed", error="Frozen model changed during collection")
        atomic_json(path / "study.json", result)
        raise ValueError(result["error"])
    return result
