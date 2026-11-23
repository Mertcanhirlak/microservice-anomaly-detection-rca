"""Pre-register fault tests without running traffic or reading held-out X/labels."""
import copy
import hashlib
import json
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from experiments.protocol import LOCK, REPO, atomic_json, build_plan, digest, load_config

DEFAULT_SPEC = REPO / "experiments/designs/fault-forward-v1.json"
PLANNING_SOURCES = ("experiments/fault_plan.py", "experiments/tests/test_fault_plan.py", "scripts/plan_fault_study.py", "FAULT_TESTS.md")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_spec(spec):
    require(spec["schema"] == "bank-fault-design/1.0" and spec["partition"] == "test", "Only test-role fault design v1 is supported")
    require(spec["purpose"] == "frozen_model_fault_screening_v1", "Unexpected research purpose")
    require(spec["timing"] == {"warmup_seconds": 90, "healthy_prefix_seconds": 60, "fault_seconds": 60, "recovery_seconds": 120}, "Version 1 timing is fixed")
    require(spec["mix"] == {"transfer": .6, "balance": .25, "history": .15}, "Keep the fitted workload mix")
    require(spec["max_in_flight"] == 32 and spec["max_dispatch_lag_ms"] == 250, "Keep the fitted dispatch policy")
    require(spec["faults"] == {"account-delay": {"kind": "delay", "target": "bank-account", "delay_ms": 700},
                                "transfer-error": {"kind": "error", "target": "bank-transfer"}}, "Version 1 treatments are fixed")
    rows = spec["sessions"]
    require(len(rows) == 6 and [row["ordinal"] for row in rows] == list(range(1, 7)), "Six ordered sessions are required")
    require(Counter((row["scenario"], row["rps"]) for row in rows) == Counter((scenario, rate) for scenario in spec["faults"] for rate in (1, 4, 10)), "Every fault/rate cell must occur exactly once")
    seeds = {}
    for row in rows:
        require(type(row["seed"]) is int, "Integer seeds required")
        require(row["rps"] not in seeds or seeds[row["rps"]] == row["seed"], "Paired fault scenarios must share their rate-specific request seed")
        seeds[row["rps"]] = row["seed"]
    require(len(set(seeds.values())) == 3, "Use distinct workload seeds across rates")
    require(spec["collection_policy"] == {"fresh_application_processes_each_session": True,
        "databases_and_volumes_retained": True, "same_application_images_as_training": True,
        "no_concurrent_builds_tests_or_analysis": True, "automatic_retry": False,
        "stop_on_first_technical_failure": True}, "Collection protection changed")
    require(spec["evaluation_policy"] == {"model_refit": False, "threshold_changes": False, "feature_changes": False,
        "missing_values": "abstain; no imputation", "negative": "pre_injection only", "positive": "injection_overlap",
        "post_fault": "recovery_unknown; excluded from binary metrics",
        "ground_truth": "injection-window overlap, not observed impact or root-cause accuracy",
        "labels_joined_after_inference": True, "performance_pass_threshold": None,
        "independent_replicates_per_cell": 1, "research_sufficiency_claimed": False}, "Frozen evaluation protection changed")
    return spec


def config_for(spec, row, study_name):
    timing = spec["timing"]
    duration = sum(timing[name] for name in ("healthy_prefix_seconds", "fault_seconds", "recovery_seconds"))
    fault = {**spec["faults"][row["scenario"]], "start_seconds": timing["healthy_prefix_seconds"],
             "duration_seconds": timing["fault_seconds"]}
    return {"schema": "bank-experiment/1.0", "name": f"fault-{row['ordinal']:02d}-{row['scenario']}-{row['rps']}rps",
        "seed": row["seed"], "warmup_seconds": timing["warmup_seconds"], "duration_seconds": duration,
        "max_in_flight": spec["max_in_flight"], "max_dispatch_lag_ms": spec["max_dispatch_lag_ms"],
        "mix": copy.deepcopy(spec["mix"]), "traffic": [{"start_seconds": 0, "end_seconds": duration, "rps": row["rps"]}],
        "fault": fault, "partition": "test", "purpose": spec["purpose"],
        "lifecycle_group": study_name+f":session-{row['ordinal']:02d}", "lifecycle_condition": "fresh"}


def plan_summary(spec):
    validate_spec(spec)
    measured = total = 0
    for row in spec["sessions"]:
        plan = build_plan(config_for(spec, row, "summary"))
        measured += sum(item["offset_ns"] >= 0 for item in plan)
        total += len(plan)
    timing = spec["timing"]
    duration = sum(timing[name] for name in ("healthy_prefix_seconds", "fault_seconds", "recovery_seconds"))
    return {"sessions": 6, "application_lifecycle_groups": 6,
        "measured_requests_expected": measured, "all_requests_with_warmup_expected": total,
        "traffic_seconds": 6*(duration+timing["warmup_seconds"]),
        "system_windows_expected_per_method": 6*duration//10,
        "pre_injection_windows_expected_per_method": 6*timing["healthy_prefix_seconds"]//10,
        "injection_overlap_windows_expected_per_method": 6*timing["fault_seconds"]//10,
        "recovery_unknown_windows_expected_per_method": 6*timing["recovery_seconds"]//10,
        "prediction_rows_expected": 6*duration//10*5*2,
        "counts_are_plan_expectations_not_observations": True}


def frozen_context(bundle):
    # Lazy ML imports keep the pure design checks usable in standard Python.
    from experiments.healthy_holdout import binding
    from ml_data.features import verify_features
    from ml_models.heldout import prepared_record
    from ml_models.study import environment
    bundle = Path(bundle).resolve()
    bound = binding(bundle)
    model = read(bundle / "manifest.json")
    require(environment() == model["environment"], "Frozen runtime differs")
    training = Path(model["feature_path"])
    verify_features(training)
    features = read(training / "manifest.json")
    require(read(REPO / "ml_data/feature_policy.json") == features["policy"], "Feature policy changed")
    require(read(REPO / "ml_models/policy.json") == model["policy"], "Model policy changed")
    for name, checksum in features["source_sha256"].items():
        require(file_hash(REPO / name) == checksum, "Feature implementation changed: " + name)
    with zipfile.ZipFile(bundle / "model-sources.zip") as archive:
        require(archive.read("ml_models/detectors.py") == (REPO / "ml_models/detectors.py").read_bytes(), "Frozen scorer changed")
    _, _, images = prepared_record(training, features)
    return {"binding": bound, "feature_sources_sha256": features["source_sha256"], "application_images": images,
        "evaluation_sources_sha256": {name: file_hash(REPO / name) for name in ("ml_models/evaluation.py", "ml_models/heldout.py")},
        "isolation_forest_used_features": {row["service"]: next(item["used_features"] for item in row["models"] if item["method"] == "isolation_forest") for row in model["services"]}}


def create_plan(spec_path, bundle, output=None):
    require(not LOCK.exists(), "Another active/interrupted experiment owns the environment")
    spec_path = Path(spec_path).resolve()
    spec = validate_spec(read(spec_path))
    context = frozen_context(bundle)
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-fault-forward")
    output = Path(output).resolve() if output is not None else REPO / "experiments/studies" / name
    output.mkdir(parents=True, exist_ok=False)
    (output / "design-spec.json").write_bytes(spec_path.read_bytes())
    rows = []
    for row in spec["sessions"]:
        file = output / f"session-{row['ordinal']:02d}.json"
        config = config_for(spec, row, output.name)
        atomic_json(file, config)
        require(load_config(file) == config, "Runner config normalization differs")
        plan = build_plan(config)
        rows.append({**row, "config_path": str(file), "config_sha256": file_hash(file), "plan_sha256": digest(plan)})
    sources = {name: file_hash(REPO / name) for name in PLANNING_SOURCES}
    with zipfile.ZipFile(output / "planning-sources.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(spec_path, "experiments/designs/fault-forward-v1.json")
        for name in sources:
            archive.write(REPO / name, name)
    record = {"schema": "bank-fault-plan/1.0", "status": "planned", "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "design_spec_sha256": file_hash(output / "design-spec.json"), "source_spec_sha256": file_hash(spec_path),
        "frozen_model": context, "design": rows, "design_sha256": digest(rows), "sessions": [],
        "summary": plan_summary(spec), "planning_sources_sha256": sources,
        "planning_sources_zip_sha256": file_hash(output / "planning-sources.zip"),
        "collection_started": False, "collector_implemented": False,
        "next_step": "Implement and validate a fault-specific batch runner against this sealed plan; do not use the healthy-only batch runner"}
    atomic_json(output / "study.json", record)
    return output


def verify_plan(path):
    require(not LOCK.exists(), "Another active/interrupted experiment owns the environment")
    path = Path(path).resolve()
    record = read(path / "study.json")
    require(record["schema"] == "bank-fault-plan/1.0" and record["status"] == "planned", "A new planned fault batch is required")
    require(not record["sessions"] and record["collection_started"] is False, "Plan already contains measurements")
    require(digest(record["design"]) == record["design_sha256"], "Preregistered session design changed")
    spec_file = path / "design-spec.json"
    require(file_hash(spec_file) == record["design_spec_sha256"], "Design specification changed")
    spec = validate_spec(read(spec_file))
    require(len(record["design"]) == len(spec["sessions"]), "Session inventory changed")
    for expected, row in zip(spec["sessions"], record["design"]):
        require(all(row[name] == value for name, value in expected.items()), "Session differs from specification")
        config_path = Path(row["config_path"]).resolve()
        require(config_path == path / f"session-{expected['ordinal']:02d}.json", "Session configuration escaped the planned directory")
        require(file_hash(config_path) == row["config_sha256"], "Session configuration changed")
        config = load_config(config_path)
        require(config == config_for(spec, expected, path.name), "Session role, lifecycle or treatment changed")
        require(digest(build_plan(config)) == row["plan_sha256"], "Scheduled workload changed")
    require(record["summary"] == plan_summary(spec), "Workload totals changed")
    require(file_hash(path / "planning-sources.zip") == record["planning_sources_zip_sha256"], "Planning source ZIP changed")
    with zipfile.ZipFile(path / "planning-sources.zip") as archive:
        require(archive.testzip() is None, "Planning source ZIP is damaged")
        require(archive.read("experiments/designs/fault-forward-v1.json") == spec_file.read_bytes(), "Archived specification differs")
        for name, checksum in record["planning_sources_sha256"].items():
            require(hashlib.sha256(archive.read(name)).hexdigest() == checksum, "Archived planning source differs")
    require(frozen_context(record["frozen_model"]["binding"]["bundle_path"]) == record["frozen_model"], "Frozen model, runtime or feature/scoring code changed")
    return {"passed": True, "study_path": str(path), "study_sha256": file_hash(path / "study.json"),
        "summary": record["summary"], "model_refitted": False, "thresholds_changed": False,
        "traffic_started": False, "collector_implemented": record["collector_implemented"],
        "interpretation": "Planning integrity only; no observed fault outcome or model performance measured"}
