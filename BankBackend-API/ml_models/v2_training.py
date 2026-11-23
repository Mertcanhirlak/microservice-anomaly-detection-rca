"""Fit and seal the registered V2 candidates. Never parse labels or score development X."""
import ctypes
import json
import os
import zipfile
from contextlib import contextmanager
from pathlib import Path

import joblib
import numpy as np
import pyarrow.parquet as pq

from experiments.campaign_processing import verify_processed
from experiments.collection_campaign import BATCH_LOCK, LOCK, file_hash, read, require
from experiments.protocol import REPO, atomic_json, digest
from ml_models.study import environment, fingerprint, utc
from ml_models.v2_detectors import METHODS, V2ServiceDetector, guard_eligibility

MODELS = REPO / "models/runs"
DEFAULT_REGISTRATION = REPO.parent / "validation/v2-development-protocol/20261031-r1/registration.json"
SPEC = Path(__file__).with_name("v2_development.json")
KEYS = ("session_id", "service", "window_index", "asof_unix_ns")
SOURCES = ("ml_models/v2_training.py", "ml_models/v2_detectors.py", "ml_models/v2_development.json",
    "ml_models/detectors.py", "ml_models/study.py", "scripts/train_anomaly_v2.py", "requirements-ml.txt",
    "ml_data/features.py", "ml_data/windowing.py", "ml_data/feature_policy.json")


def identity(row):
    return tuple(row[name] for name in KEYS)


def output_path(path):
    path = Path(path).resolve()
    require(path.parent == MODELS.resolve(), "Use a new direct child of models/runs")
    return path


@contextmanager
def offline_owner(output):
    require(not LOCK.exists() and not BATCH_LOCK.exists(), "An experiment or offline batch owns the environment")
    owner = {"kind": "v2-training", "phase": "fit_calibrate", "pid": os.getpid(),
        "output_path": str(output), "started_at_utc": utc()}
    BATCH_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with BATCH_LOCK.open("x", encoding="utf-8") as stream:
        json.dump(owner, stream)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        require(not LOCK.exists(), "A measurement acquired the environment concurrently")
        yield
    finally:
        require(read(BATCH_LOCK) == owner, "Model batch lock ownership changed")
        BATCH_LOCK.unlink()


def file_inventory(path, inventory):
    require(all((path / name).resolve().is_relative_to(path.resolve()) and file_hash(path / name) == value
        for name, value in inventory.items()), "Artifact checksum mismatch")


def registered_inputs(registration, spec_path=SPEC):
    registration = Path(registration).resolve()
    reg, spec = read(registration), read(spec_path)
    file_inventory(registration.parent, read(registration.parent / "seal.json")["files_sha256"])
    require(file_hash(spec_path) == reg["protocol_sha256"], "Registered V2 protocol changed")
    require(reg["status"] == "registered_protocol" and reg["ready_for_development"], "Protocol is not ready")
    current = environment()
    require(current["python"] == reg["runtime"]["python"].split()[0] and all(
        current["packages"].get(name) == value for name, value in reg["runtime"]["packages"].items()), "Runtime changed since protocol registration")
    require(spec["schema"] == "bank-anomaly-v2-development/1.0" and spec["revision"] == reg["revision"], "Protocol schema/revision differs")
    require([r["id"] for r in spec["methods"]] == list(METHODS), "Method contract differs")
    with zipfile.ZipFile(registration.parent / "protocol-snapshot.zip") as archive:
        require(archive.testzip() is None and json.loads(archive.read("protocol.json")) == spec, "Registered snapshot differs")
    dataset = (REPO / spec["input"]["collection"]).resolve()
    require(dataset == Path(reg["input_collection"]).resolve(), "Input collection differs from registration")
    file_inventory(dataset, reg["input_bindings_sha256"])
    checked = verify_processed(dataset)
    selection, feature_record = read(dataset / "selection.json"), read(dataset / "features/manifest.json")
    require(feature_record["schema"] == spec["features"]["schema"] and
        feature_record["policy"]["bank_candidate_features"] == spec["features"]["allowlist"], "Feature contract differs")
    wanted = {"train_candidate": spec["input"]["train_candidate_ordinals"], "validation": spec["input"]["validation_ordinals"],
        "control": spec["input"]["development_control_ordinals"], "fault": spec["input"]["development_fault_ordinals"]}
    require(wanted == reg["role_ordinals"], "Registered role selection differs")
    flat = [n for rows in wanted.values() for n in rows]
    require(len(flat) == len(set(flat)) and sorted(flat) == sorted(r["ordinal"] for r in selection["admitted_sessions"]), "Role inventory overlaps or differs")
    approved = {"train": set(), "validation": set()}
    for row in selection["admitted_sessions"]:
        role = "train_candidate" if row["ordinal"] in wanted["train_candidate"] else "validation" if row["ordinal"] in wanted["validation"] else "development_only"
        require(row["role"] == role and row["ordinal"] not in spec["input"]["excluded_ordinals"], "Session role or exclusion differs")
        require((row["scenario"] != "healthy") == (row["ordinal"] in wanted["fault"]), "Healthy/fault selection differs")
        if role in {"train_candidate", "validation"}:
            approved["train" if role == "train_candidate" else role].add("bank:"+row["run_id"])
    prepared = read(dataset / "prepared/manifest.json")
    for row in prepared["sessions"]:
        if row["session_id"] in approved["train"] | approved["validation"]:
            require(row["source"] == "bank" and not row["config"].get("fault"), "Fault or external data entered model fitting")
    require(not approved["train"] & approved["validation"], "Train/validation identity overlap")
    return {"spec": spec, "registration": reg, "dataset": dataset, "features": feature_record,
        "approved": approved, "checks": checked, "registration_path": registration}


def load_service_inputs(features, service, names, approved):
    """Arrow filters never materialize development numeric rows in this fit loader."""
    require(set(approved) == {"train", "validation"} and not approved["train"] & approved["validation"], "Overlapping registered roles")
    windows = pq.read_table(features / "windows.parquet", filters=[("partition", "in", ["train", "validation"]),
        ("service", "=", service)]).to_pylist()
    ids = sorted(approved["train"] | approved["validation"])
    matrix = pq.read_table(features / "bank-matrix.parquet", filters=[("session_id", "in", ids), ("service", "=", service)]).to_pylist()
    index = {identity(w): w for w in windows}
    require(len(index) == len(windows) and len({identity(r) for r in matrix}) == len(matrix), "Duplicate fit input keys")
    require(set(index) == {identity(r) for r in matrix}, "Matrix/window key mismatch")
    result = {role: {"values": [], "keys": []} for role in ("train", "validation")}
    heads = {"current_latency_upper": "trace_latency_p50_seconds", "current_error_upper": "trace_error_fraction"}
    result["guards"] = {head: {"values": [], "keys": []} for head in heads}
    for row in matrix:
        window = index[identity(row)]
        role, sid = window["partition"], row["session_id"]
        require(sid in approved[role], "A numeric row crossed the registered roles")
        require(window["maximum_used_unix_ns"] is None or window["maximum_used_unix_ns"] <= window["asof_unix_ns"], "Future fit/calibration observation")
        key = {name: row[name] for name in KEYS}
        eligible = window["eligible_for_bank_fitting"] if role == "train" else window["eligible_for_bank_scoring"]
        if eligible:
            values = [row[name] for name in names]
            require(all(v is not None and np.isfinite(v) for v in values), "Eligible input has missing/non-finite values")
            result[role]["values"].append(values)
            result[role]["keys"].append(key)
        if role == "validation":
            window["quality"] = json.loads(window["quality_json"])
            for head, feature in heads.items():
                if guard_eligibility(window, row, feature)[0]:
                    result["guards"][head]["values"].append(row[feature])
                    result["guards"][head]["keys"].append(key)
    return result


def protected_v1():
    baseline = read(REPO.parent / "validation/collection-campaign/v1-baseline-20261030.json")["files_sha256"]
    require(all(file_hash(REPO.parent / name) == value for name, value in baseline.items()), "Frozen V1 model/evaluation changed")
    return baseline


def check_registered_matrices(inputs, registration_row, names):
    for role in ("train", "validation"):
        data = inputs[role]
        require(len(data["keys"]) == registration_row[role+"_rows"] and
            digest(data["keys"]) == registration_row[role+"_keys_sha256"] and
            digest([dict(zip(names, values)) for values in data["values"]]) == registration_row[role+"_numeric_input_sha256"],
            "Fit/calibration keys or X differ from protocol readiness")
    require({head: len(data["keys"]) for head, data in inputs["guards"].items()} == registration_row["validation_current_head_rows"],
        "Guard calibration selection differs from protocol readiness")


def fit_v2(output, registration=DEFAULT_REGISTRATION):
    output = output_path(output)
    require(not output.exists(), "Model output already exists; do not overwrite or retry a partial fit")
    with offline_owner(output):
        context = registered_inputs(registration)
        baseline = protected_v1()
        spec, reg, dataset = context["spec"], context["registration"], context["dataset"]
        output.mkdir(parents=True, exist_ok=False)
        record = {"schema": "bank-v2-development-bundle/1.0", "status": "fitting", "created_at_utc": utc(),
            "revision": spec["revision"], "scope": "candidate training for exploratory development; not final blind-test model",
            "protocol_sha256": reg["protocol_sha256"], "registration_path": str(context["registration_path"]),
            "registration_sha256": file_hash(context["registration_path"]), "input_collection": str(dataset),
            "input_bindings_sha256": reg["input_bindings_sha256"], "environment": environment(),
            "methods": list(METHODS), "feature_names": spec["features"]["allowlist"], "services": [],
            "development_X_used_during_fit": False, "evaluation_labels_parsed_during_fit": False,
            "development_scored": False, "final_model_freeze": False, "research_sufficiency_claimed": False,
            "remaining_before_final_freeze": reg["remaining_before_final_freeze"], "frozen_v1_sha256": baseline}
        atomic_json(output / "manifest.json", record)
        (output / "protocol.json").write_bytes(SPEC.read_bytes())
        (output / "registration.json").write_bytes(context["registration_path"].read_bytes())
        models, provenance = {}, []
        try:
            for service in context["features"]["policy"]["bank_services"]:
                inputs = load_service_inputs(dataset / "features", service, record["feature_names"], context["approved"])
                check_registered_matrices(inputs, next(r for r in reg["per_service_readiness"] if r["service"] == service), record["feature_names"])
                x, val = (np.asarray(inputs[role]["values"], dtype=float) for role in ("train", "validation"))
                details = []
                for method in METHODS:
                    detector = V2ServiceDetector(method, record["feature_names"], spec).fit(x)
                    detector.calibrate(val, {head: data["values"] for head, data in inputs["guards"].items()} if method == "hybrid_if_guards" else None)
                    models[(service, method)] = detector
                    details.append(detector.metadata())
                record["services"].append({"service": service, "train_X_sha256": fingerprint(x),
                    "validation_X_sha256": fingerprint(val), "models": details})
                provenance.append({"service": service, "train_keys": inputs["train"]["keys"],
                    "validation_keys": inputs["validation"]["keys"], "guard_validation_keys": {
                        head: data["keys"] for head, data in inputs["guards"].items()}})
                print(json.dumps({"service": service, "models_trained": len(details), "train_rows": len(x),
                    "validation_rows": len(val), "guard_validation_rows": {h: len(d["keys"]) for h, d in inputs["guards"].items()}}), flush=True)
            joblib.dump(models, output / "models.joblib", compress=3)
            atomic_json(output / "fit-provenance.json", provenance)
            with zipfile.ZipFile(output / "model-sources.zip", "x", zipfile.ZIP_DEFLATED) as archive:
                for name in SOURCES:
                    archive.write(REPO / name, name)
            file_inventory(dataset, record["input_bindings_sha256"])
            protected_v1()
            record.update(status="frozen_for_development", frozen_at_utc=utc())
            record["outputs_sha256"] = {p.name: file_hash(p) for p in output.iterdir() if p.is_file() and p.name != "manifest.json"}
            atomic_json(output / "manifest.json", record)
            atomic_json(output / "bundle-seal.json", {"manifest_sha256": file_hash(output / "manifest.json")})
            return verify_v2(output)
        except BaseException as error:
            record.update(status="interrupted" if isinstance(error, KeyboardInterrupt) else "failed", error=str(error) or type(error).__name__)
            atomic_json(output / "manifest.json", record)
            raise


def verify_v2(path):
    """Verify all files/provenance without loading a Python pickle."""
    path = output_path(path)
    record = read(path / "manifest.json")
    require(record["schema"] == "bank-v2-development-bundle/1.0" and record["status"] == "frozen_for_development", "V2 candidate fit is incomplete")
    require(file_hash(path / "manifest.json") == read(path / "bundle-seal.json")["manifest_sha256"], "Model manifest checksum mismatch")
    file_inventory(path, record["outputs_sha256"])
    require(not record["development_X_used_during_fit"] and not record["evaluation_labels_parsed_during_fit"] and not record["final_model_freeze"], "V2 training scope differs")
    reg, spec = read(path / "registration.json"), read(path / "protocol.json")
    require(file_hash(path / "protocol.json") == record["protocol_sha256"] == reg["protocol_sha256"], "Saved protocol differs")
    require(file_hash(path / "registration.json") == record["registration_sha256"], "Saved registration differs")
    expected = {r["service"]: r for r in reg["per_service_readiness"]}
    provenance = read(path / "fit-provenance.json")
    require(len(provenance) == len(expected) and {r["service"] for r in provenance} == set(expected), "Service provenance inventory differs")
    totals = {"train": 0, "validation": 0}
    for row in provenance:
        service = row["service"]
        for role in totals:
            keys = row[role+"_keys"]
            require(len(keys) == expected[service][role+"_rows"] and digest(keys) == expected[service][role+"_keys_sha256"], "Training/calibration key binding differs")
            require(all(k["service"] == service for k in keys) and len({identity(k) for k in keys}) == len(keys), "Duplicate or foreign provenance key")
            totals[role] += len(keys)
        require(not {k["session_id"] for k in row["train_keys"]} & {k["session_id"] for k in row["validation_keys"]}, "Training/validation role overlap")
        require({head: len(keys) for head, keys in row["guard_validation_keys"].items()} == expected[service]["validation_current_head_rows"], "Guard calibration count differs")
        require(all(len(keys) == len({identity(k) for k in keys}) for keys in row["guard_validation_keys"].values()), "Duplicate guard calibration keys")
        require(all(k["service"] == service and k["session_id"] in {v["session_id"] for v in row["validation_keys"]}
            for keys in row["guard_validation_keys"].values() for k in keys), "Guard calibration crossed validation roles")
    require(len(record["services"]) == len(expected) and {s["service"] for s in record["services"]} == set(expected), "Model service inventory differs")
    for service in record["services"]:
        require([m["method"] for m in service["models"]] == list(METHODS), "Model method inventory differs")
        for model in service["models"]:
            require(model["train_rows"] == expected[service["service"]]["train_rows"] and
                model["validation_rows"] == expected[service["service"]]["validation_rows"], "Method sample count differs")
            require(model["threshold"] == max(model["validation_scores"]), "Threshold is not the registered validation maximum")
            for head, detail in model["guards"].items():
                require(detail["validation_rows"] == expected[service["service"]]["validation_current_head_rows"][head] and
                    detail["threshold"] == max(detail["validation_scores"]), "Guard threshold/count differs")
    return {"passed": True, "status": record["status"], "services": len(expected),
        "models": sum(len(s["models"]) for s in record["services"]), "unique_training_vectors": totals["train"],
        "unique_full_vector_validation": totals["validation"], "development_scored": record["development_scored"],
        "final_model_freeze": False, "bundle_path": str(path)}


def process_alive(pid):
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes, kernel.OpenProcess.restype = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32], ctypes.c_void_p
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return ctypes.get_last_error() != 87  # Access denied/unknown is treated as live.
    try:
        code = ctypes.c_uint32()
        kernel.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        require(kernel.GetExitCodeProcess(handle, ctypes.byref(code)), "Cannot establish process liveness")
        return code.value == 259
    finally:
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel.CloseHandle(handle)


def recover_v2(path):
    path = output_path(path)
    owner = read(BATCH_LOCK)
    require(owner.get("kind") == "v2-training" and Path(owner["output_path"]).resolve() == path, "Lock belongs to another operation")
    require(type(owner["pid"]) is int and owner["pid"] > 0, "Invalid model owner PID")
    require(not process_alive(owner["pid"]), "Training owner is still alive; recovery refused")
    require(not LOCK.exists(), "An experiment lock exists; do not recover a model batch")
    result = {"status": "interrupted", "retry_allowed": False, "bundle_path": str(path)}
    if (path / "manifest.json").exists():
        record = read(path / "manifest.json")
        if record["status"] == "frozen_for_development":
            result = verify_v2(path)
        else:
            record.update(status="interrupted", recovered_at_utc=utc())
            atomic_json(path / "manifest.json", record)
    require(read(BATCH_LOCK) == owner, "Lock ownership changed during recovery")
    BATCH_LOCK.unlink()
    return result
