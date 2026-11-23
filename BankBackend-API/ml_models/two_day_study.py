"""Registered two-day training and a separate healthy next-day development check."""
from collections import Counter, defaultdict
from pathlib import Path
import json
import zipfile

import joblib
import numpy as np
import pyarrow.parquet as pq

from experiments.collection_campaign import file_hash, read, require
from experiments.protocol import REPO, atomic_json, digest
from ml_models.study import environment, fingerprint, utc
from ml_models import two_day_inputs as inputs
from ml_models.v2_detectors import METHODS, V2ServiceDetector, combine_decisions, guard_eligibility
from ml_models.v2_training import SOURCES as BASE_SOURCES, protected_v1, process_alive

SPEC = REPO / "ml_models/two_day_protocol.json"
BASE_SPEC = REPO / "ml_models/v2_development.json"
MODELS = REPO / "models/runs"
REGISTRATIONS = REPO.parent / "validation/two-day-protocol"
DEFAULT_REGISTRATION = REGISTRATIONS / "20261102-r2"
SOURCES = tuple(dict.fromkeys((*BASE_SOURCES, "ml_models/two_day_inputs.py", "ml_models/two_day_study.py",
    "ml_models/two_day_protocol.json", "scripts/two_day_study.py")))
HEADS = {"current_latency_upper": "trace_latency_p50_seconds", "current_error_upper": "trace_error_fraction"}


def protect_history():
    v1 = protected_v1()
    previous = read(REPO.parent / "validation/balanced-completion-20261101/preflight.json")
    for group in ("original_evidence_hashes", "protected_v2_files"):
        inputs.verify_bindings(previous[group])
    return {"frozen_v1_files": len(v1), "frozen_v2_files": len(previous["protected_v2_files"]),
        "original_evidence_files": len(previous["original_evidence_hashes"])}


def source_hashes():
    return {name: file_hash(REPO / name) for name in SOURCES}


def approved_sessions(roster, plan):
    approved = {"train": sorted(r["session_id"] for r in roster if r["partition"] == "train" and r["day"] in plan["train_days"]),
        "validation": sorted(r["session_id"] for r in roster if r["partition"] == "validation" and r["day"] in plan["calibration_days"]),
        "evaluation": sorted(r["session_id"] for r in roster if r["partition"] == "validation" and r["day"] in plan["evaluation_days"])}
    require(all(not set(approved[a]) & set(approved[b]) for a, b in (("train", "validation"), ("train", "evaluation"), ("validation", "evaluation"))), "Registered learning/calibration/evaluation roles overlap")
    return approved


def numeric_rows(path, service, ids):
    require(ids, "Explicit non-empty session selection is required")
    filters = [("session_id", "in", sorted(ids)), ("service", "=", service)]
    windows = pq.read_table(path / "windows.parquet", filters=filters).to_pylist()
    matrix = pq.read_table(path / "bank-matrix.parquet", filters=filters).to_pylist()
    index = {inputs.identity(w): w for w in windows}
    require(len(index) == len(windows) == len(matrix) and set(index) == {inputs.identity(r) for r in matrix}, "Numeric/window keys differ")
    require({r["session_id"] for r in windows} == set(ids), "A selected session is absent")
    result = []
    for row in sorted(matrix, key=inputs.identity):
        window = index[inputs.identity(row)]
        require(window["maximum_used_unix_ns"] is None or window["maximum_used_unix_ns"] <= window["asof_unix_ns"], "Future model observation")
        window["quality"] = json.loads(window["quality_json"])
        result.append((window, row))
    return result


def load_training(path, service, names, approved):
    require(not set(approved["train"]) & set(approved["validation"]), "Fit/calibration role overlap")
    require(not set(approved.get("evaluation", [])) & (set(approved["train"]) | set(approved["validation"])), "Held-out session entered learning")
    data = {role: {"keys": [], "values": []} for role in ("train", "validation")}
    data["guards"] = {head: {"keys": [], "values": []} for head in HEADS}
    for window, row in numeric_rows(path, service, set(approved["train"]) | set(approved["validation"])):
        role = window["partition"]
        require(role in {"train", "validation"} and row["session_id"] in approved[role], "Window crossed registered model roles")
        key = {n: row[n] for n in inputs.KEYS}
        if (window["eligible_for_bank_fitting"] if role == "train" else window["eligible_for_bank_scoring"]):
            values = [row[n] for n in names]
            require(all(v is not None and np.isfinite(v) for v in values), "Eligible numeric input is missing/non-finite")
            data[role]["keys"].append(key)
            data[role]["values"].append(values)
        if role == "validation":
            for head, feature in HEADS.items():
                if guard_eligibility(window, row, feature)[0]:
                    data["guards"][head]["keys"].append(key)
                    data["guards"][head]["values"].append(row[feature])
    return data


def numeric_binding(data, names):
    result = {}
    for role in ("train", "validation"):
        result[role] = {"rows": len(data[role]["keys"]), "keys_sha256": digest(data[role]["keys"]),
            "numeric_sha256": digest([dict(zip(names, row)) for row in data[role]["values"]])}
    result["guards"] = {head: {"rows": len(d["keys"]), "keys_sha256": digest(d["keys"]), "numeric_sha256": digest(d["values"])}
        for head, d in data["guards"].items()}
    return result


def validate_protocol(spec):
    require(spec["schema"] == "bank-two-day-study-protocol/1.0" and spec["revision"] == "20261102-r2", "Unsupported protocol")
    require(spec["plans"]["joint"]["train_days"] == [1, 2] and spec["plans"]["joint"]["calibration_days"] == [1, 2] and not spec["plans"]["joint"]["evaluation_days"], "Joint plan differs")
    cross = spec["plans"]["cross_day"]
    require(cross["train_days"] == [1] and cross["calibration_days"] == [1] and cross["evaluation_days"] == [2] and cross["evaluation_partition"] == "validation", "Day-two data entered the cross-day learning/calibration contract")
    require(not spec["method_math_and_hyperparameters_changed"] and not spec["features_changed"] and not spec["missing_values_imputed"], "Method/feature contract changed")


def register(path=DEFAULT_REGISTRATION, dataset=inputs.DEFAULT_INPUTS):
    path, dataset = inputs.confined(path, REGISTRATIONS), Path(dataset).resolve()
    require(not path.exists(), "Registration already exists; do not overwrite")
    with inputs.owner("register_two_day_protocol", path):
        checks = inputs.verify_inputs(dataset)
        spec, base = read(SPEC), read(BASE_SPEC)
        validate_protocol(spec)
        require([m["id"] for m in base["methods"]] == list(METHODS), "Base method inventory changed")
        roster = read(dataset / "selection.json")["sessions"]
        policy = read(dataset / "manifest.json")["policy"]
        require(policy["bank_candidate_features"] == base["features"]["allowlist"] and policy["window_seconds"] == 10 and policy["history_seconds"] == 60, "Feature contract changed")
        record = {"schema": "bank-two-day-registration/1.0", "status": "registered", "created_at_utc": utc(),
            "revision": spec["revision"], "input_path": str(dataset), "input_manifest_sha256": file_hash(dataset / "manifest.json"),
            "input_checks": checks, "runtime": environment(), "source_sha256": source_hashes(),
            "protected_history": protect_history(), "plans": {}, "candidate_scores_examined": False}
        names = base["features"]["allowlist"]
        for mode, plan in spec["plans"].items():
            approved = approved_sessions(roster, plan)
            rows = []
            for service in policy["bank_services"]:
                data = load_training(dataset, service, names, approved)
                binding = numeric_binding(data, names)
                require(binding["train"]["rows"] >= base["features"]["minimum_fit_rows_per_service"] and binding["validation"]["rows"] >= base["features"]["minimum_calibration_rows_per_service_or_head"] and all(d["rows"] >= base["features"]["minimum_calibration_rows_per_service_or_head"] for d in binding["guards"].values()), "Insufficient registered training/calibration data")
                rows.append({"service": service, **binding})
            record["plans"][mode] = {"approved": approved, "services": rows,
                "training_graph_sha256": file_hash(dataset / f"training-topology-{mode}.json")}
        path.mkdir(parents=True, exist_ok=False)
        atomic_json(path / "protocol.json", spec)
        atomic_json(path / "algorithm-contract.json", base)
        with zipfile.ZipFile(path / "protocol-sources.zip", "x", zipfile.ZIP_DEFLATED) as archive:
            for name in SOURCES:
                archive.write(REPO / name, name)
        inputs.finish(path, record)
    return {"passed": True, "registration": str(path), "revision": record["revision"],
        "plan_rows": {mode: {role: sum(s[role]["rows"] for s in p["services"]) for role in ("train", "validation")} for mode, p in record["plans"].items()}}


def registered(path):
    path = Path(path).resolve()
    record = inputs.verify_files(path, "bank-two-day-registration/1.0", "registered")
    require(record["runtime"] == environment(), "Registered runtime changed")
    require(record["source_sha256"] == source_hashes(), "Registered training/scoring source changed")
    spec, base = read(path / "protocol.json"), read(path / "algorithm-contract.json")
    validate_protocol(spec)
    require(base == read(BASE_SPEC), "Frozen algorithm contract changed")
    dataset = Path(record["input_path"])
    require(file_hash(dataset / "manifest.json") == record["input_manifest_sha256"], "Registered input manifest changed")
    inputs.verify_inputs(dataset)
    roster = read(dataset / "selection.json")["sessions"]
    for mode, plan in spec["plans"].items():
        require(approved_sessions(roster, plan) == record["plans"][mode]["approved"], "Registered roles/day selection changed")
    return record, spec, base, dataset


def model_path(path):
    path = Path(path).resolve()
    require(path.parent == MODELS.resolve(), "Model/evaluation output must be a direct child of models/runs")
    return path


def fit(mode, output, registration=DEFAULT_REGISTRATION):
    output = model_path(output)
    require(mode in {"joint", "cross_day"} and not output.exists(), "Unknown mode or output already exists")
    with inputs.owner("fit_" + mode, output):
        reg, spec, base, dataset = registered(registration)
        protect_history()
        plan = reg["plans"][mode]
        output.mkdir(parents=True, exist_ok=False)
        record = {"schema": "bank-two-day-model/1.0", "status": "fitting", "created_at_utc": utc(), "mode": mode,
            "registration_path": str(Path(registration).resolve()), "registration_manifest_sha256": file_hash(Path(registration) / "manifest.json"),
            "revision": reg["revision"], "input_manifest_sha256": reg["input_manifest_sha256"],
            "runtime": reg["runtime"], "source_sha256": reg["source_sha256"], "services": [],
            "heldout_X_used_during_fit": False, "evaluation_labels_parsed": False, "final_model_freeze": False}
        atomic_json(output / "manifest.json", record)
        models, provenance = {}, []
        try:
            for expected in plan["services"]:
                service = expected["service"]
                data = load_training(dataset, service, base["features"]["allowlist"], plan["approved"])
                require(numeric_binding(data, base["features"]["allowlist"]) == {k: v for k, v in expected.items() if k != "service"}, "Registered numeric X/keys changed")
                x, val = (np.asarray(data[role]["values"], dtype=float) for role in ("train", "validation"))
                details = []
                for method in METHODS:
                    detector = V2ServiceDetector(method, base["features"]["allowlist"], base).fit(x)
                    detector.calibrate(val, {h: d["values"] for h, d in data["guards"].items()} if method == "hybrid_if_guards" else None)
                    models[(service, method)] = detector
                    details.append(detector.metadata())
                provenance.append({"service": service, "train_keys": data["train"]["keys"], "validation_keys": data["validation"]["keys"], "guard_validation_keys": {h: d["keys"] for h, d in data["guards"].items()}})
                record["services"].append({"service": service, "train_X_sha256": fingerprint(x), "validation_X_sha256": fingerprint(val), "models": details})
                print(json.dumps({"mode": mode, "service": service, "models": 4, "train_rows": len(x), "validation_rows": len(val)}), flush=True)
            joblib.dump(models, output / "models.joblib", compress=3)
            atomic_json(output / "fit-provenance.json", provenance)
            (output / "training-topology.json").write_bytes((dataset / f"training-topology-{mode}.json").read_bytes())
            (output / "registration.json").write_bytes((Path(registration) / "manifest.json").read_bytes())
            (output / "protocol.json").write_bytes((Path(registration) / "protocol.json").read_bytes())
            (output / "algorithm-contract.json").write_bytes((Path(registration) / "algorithm-contract.json").read_bytes())
            with zipfile.ZipFile(output / "model-sources.zip", "x", zipfile.ZIP_DEFLATED) as archive:
                for name in SOURCES:
                    archive.write(REPO / name, name)
            require(source_hashes() == reg["source_sha256"], "Source changed during training")
            protect_history()
            record.update(status="frozen_for_development", frozen_at_utc=utc())
            inputs.finish(output, record)
        except BaseException as error:
            record.update(status="interrupted" if isinstance(error, KeyboardInterrupt) else "failed", error=str(error))
            atomic_json(output / "manifest.json", record)
            raise
    return verify_bundle(output)


def verify_bundle(path):
    path = model_path(path)
    record = inputs.verify_files(path, "bank-two-day-model/1.0", "frozen_for_development")
    reg = read(path / "registration.json")
    require(file_hash(path / "registration.json") == record["registration_manifest_sha256"], "Bundle registration binding changed")
    require(not record["heldout_X_used_during_fit"] and not record["evaluation_labels_parsed"] and not record["final_model_freeze"], "Bundle scope differs")
    plan = reg["plans"][record["mode"]]
    expected = {r["service"]: r for r in plan["services"]}
    provenance = read(path / "fit-provenance.json")
    require(len(provenance) == len(expected) and {r["service"] for r in provenance} == set(expected), "Service provenance inventory differs")
    totals = Counter()
    for row in provenance:
        service = row["service"]
        for role in ("train", "validation"):
            keys = row[role + "_keys"]
            require(len(keys) == expected[service][role]["rows"] and digest(keys) == expected[service][role]["keys_sha256"], "Fit/calibration key binding differs")
            require(all(k["service"] == service and k["session_id"] in plan["approved"][role] for k in keys), "Foreign fitting/calibration session")
            totals[role] += len(keys)
        for head, keys in row["guard_validation_keys"].items():
            require(len(keys) == expected[service]["guards"][head]["rows"] and digest(keys) == expected[service]["guards"][head]["keys_sha256"] and
                all(k["service"] == service and k["session_id"] in plan["approved"]["validation"] for k in keys), "Guard provenance differs")
    require(len(record["services"]) == len(expected) and {r["service"] for r in record["services"]} == set(expected), "Service model inventory differs")
    for row in record["services"]:
        wanted = expected[row["service"]]
        require([m["method"] for m in row["models"]] == list(METHODS), "Method inventory differs")
        for model in row["models"]:
            require(model["train_rows"] == wanted["train"]["rows"] and model["validation_rows"] == wanted["validation"]["rows"] and model["threshold"] == max(model["validation_scores"]), "Model calibration/count differs")
            for head, guard in model["guards"].items():
                require(guard["threshold"] == max(guard["validation_scores"]) and guard["validation_rows"] == wanted["guards"][head]["rows"], "Guard calibration differs")
    graph = read(path / "training-topology.json")
    require(file_hash(path / "training-topology.json") == plan["training_graph_sha256"] and {r["session_id"] for r in graph["sessions"]} == set(plan["approved"]["train"]), "Training graph crosses registered days/roles")
    return {"passed": True, "mode": record["mode"], "models": 4 * len(expected), "training_vectors": totals["train"], "calibration_vectors": totals["validation"], "bundle": str(path), "final_model_freeze": False}


def predict_batch(detector, rows):
    """Vectorized scoring with exactly the existing per-head decision semantics."""
    complete = [i for i, (w, _) in enumerate(rows) if w["eligible_for_bank_scoring"]]
    primary = "reference_if" if detector.method == "hybrid_if_guards" else detector.method
    score = detector.score_complete([[rows[i][1][n] for n in detector.names] for i in complete]) if complete else []
    primary_scores = dict(zip(complete, map(float, score)))
    guard_scores, availability = {}, {}
    for head, detail in detector.guards.items():
        availability[head] = [guard_eligibility(w, r, detail["feature"]) for w, r in rows]
        valid = [i for i, (passed, _) in enumerate(availability[head]) if passed]
        scores = detector.guard_scores(head, [rows[i][1][detail["feature"]] for i in valid]) if valid else []
        guard_scores[head] = dict(zip(valid, map(float, scores)))
    result = []
    for i, (window, row) in enumerate(rows):
        value = primary_scores.get(i)
        heads = {primary: {"score": value, "threshold": detector.threshold, "alarm": bool(value > detector.threshold) if value is not None else None}}
        for head, detail in detector.guards.items():
            value = guard_scores[head].get(i)
            heads[head] = {"score": value, "threshold": detail["threshold"], "alarm": bool(value > detail["threshold"]) if value is not None else None,
                "unavailable_reason": availability[head][i][1]}
        alarm = combine_decisions([h["alarm"] for h in heads.values()])
        result.append({**{n: row[n] for n in inputs.KEYS}, "method": detector.method,
            "window_start_unix_ns": window["window_start_unix_ns"], "alarm": alarm, "heads": heads,
            "triggered_heads": [h for h, d in heads.items() if d["alarm"] is True],
            "unavailable_heads": [h for h, d in heads.items() if d["alarm"] is None]})
    return result


def healthy_counts(rows, seconds):
    counts = Counter("false_positive" if r["alarm"] is True else "true_negative" if r["alarm"] is False else "unknown" for r in rows)
    decided = counts["false_positive"] + counts["true_negative"]
    episodes, previous = 0, None
    for row in sorted(rows, key=lambda r: (r["session_id"], r["window_index"])):
        if row["alarm"] is True and not (previous and previous["alarm"] is True and previous["session_id"] == row["session_id"] and previous["window_index"] + 1 == row["window_index"]):
            episodes += 1
        previous = row
    hours = len(rows) * seconds / 3600
    return {"windows": len(rows), "false_positive": counts["false_positive"], "true_negative": counts["true_negative"], "unknown": counts["unknown"],
        "false_alarm_fraction_decided": counts["false_positive"] / decided if decided else None,
        "false_alarm_fraction_all": counts["false_positive"] / len(rows) if rows else None,
        "decision_coverage": decided / len(rows) if rows else None, "measured_hours": hours,
        "false_positive_windows_per_hour": counts["false_positive"] / hours if hours else None,
        "alarm_episodes": episodes, "alarm_episodes_per_hour": episodes / hours if hours else None}


def summarize(predictions, services, seconds=10):
    service_rows, groups = defaultdict(list), defaultdict(list)
    seen = set()
    for row in predictions:
        key = (*inputs.identity(row), row["method"])
        require(key not in seen, "Duplicate prediction key")
        seen.add(key)
        service_rows[(row["method"], row["service"])].append(row)
        groups[(row["method"], row["session_id"], row["window_index"], row["asof_unix_ns"])].append(row)
    system = defaultdict(list)
    for (method, sid, index, asof), rows in sorted(groups.items()):
        require(len(rows) == len(services) and {r["service"] for r in rows} == set(services), "Incomplete system service inventory")
        system[method].append({"session_id": sid, "window_index": index, "asof_unix_ns": asof,
            "alarm": combine_decisions([r["alarm"] for r in rows])})
    require(set(system) == set(METHODS), "Missing evaluated method")
    expected = {(r["session_id"], r["window_index"], r["asof_unix_ns"]) for r in system[METHODS[0]]}
    require(all({(r["session_id"], r["window_index"], r["asof_unix_ns"]) for r in rows} == expected for rows in system.values()), "Methods evaluated different windows")
    per_session = []
    for method, rows in system.items():
        for sid in sorted({r["session_id"] for r in rows}):
            per_session.append({"method": method, "session_id": sid, **healthy_counts([r for r in rows if r["session_id"] == sid], seconds)})
    return {"methods": {method: healthy_counts(rows, seconds) for method, rows in system.items()},
        "per_service": [{"method": method, "service": service, **healthy_counts(rows, seconds)} for (method, service), rows in sorted(service_rows.items())],
        "per_session": per_session,
        "directional_reference_system_disagreements": sum(a["alarm"] != b["alarm"] for a, b in zip(system["reference_robust"], system["directional_robust"])),
        "fault_recall_measured": False, "final_test": False, "candidate_selection": "deferred_until_independent_control_fault_development"}


def evaluate(cross_bundle, joint_bundle, output, registration=DEFAULT_REGISTRATION):
    output, cross_bundle, joint_bundle = map(model_path, (output, cross_bundle, joint_bundle))
    require(not output.exists(), "Evaluation output already exists; never overwrite")
    with inputs.owner("healthy_cross_day_evaluation", output):
        reg, spec, base, dataset = registered(registration)
        cross, joint = verify_bundle(cross_bundle), verify_bundle(joint_bundle)
        require(cross["mode"] == "cross_day" and joint["mode"] == "joint", "Both registered candidate bundles must be frozen first")
        manifest_hash = file_hash(Path(registration) / "manifest.json")
        for path in (cross_bundle, joint_bundle):
            record = read(path / "manifest.json")
            require(record["registration_manifest_sha256"] == manifest_hash and record["source_sha256"] == source_hashes(), "Evaluation bundle source/registration differs")
        approved = reg["plans"]["cross_day"]["approved"]
        require(approved["evaluation"] and not set(approved["evaluation"]) & (set(approved["train"]) | set(approved["validation"])), "Evaluation overlaps cross-day learning/calibration")
        # Only locally trained, hash-verified model data is deserialized.
        models = joblib.load(cross_bundle / "models.joblib")
        services = [r["service"] for r in reg["plans"]["cross_day"]["services"]]
        require(set(models) == {(s, m) for s in services for m in METHODS}, "Serialized model inventory differs")
        output.mkdir(parents=True, exist_ok=False)
        record = {"schema": "bank-two-day-evaluation/1.0", "status": "evaluating", "created_at_utc": utc(),
            "registration_path": str(Path(registration).resolve()), "registration_manifest_sha256": manifest_hash,
            "frozen_bundles": {str(p): file_hash(p / "manifest.json") for p in (cross_bundle, joint_bundle)},
            "source_sha256": source_hashes(), "healthy_only": True, "final_test": False}
        atomic_json(output / "manifest.json", record)
        try:
            predictions = []
            for service in services:
                rows = numeric_rows(dataset, service, approved["evaluation"])
                require(all(w["partition"] == "validation" for w, _ in rows), "Evaluation role changed")
                for method in METHODS:
                    predictions.extend(predict_batch(models[(service, method)], rows))
            require({r["session_id"] for r in predictions} == set(approved["evaluation"]), "Evaluation omitted sessions")
            with (output / "predictions.jsonl").open("x", encoding="utf-8") as stream:
                for row in predictions:
                    stream.write(json.dumps(row, allow_nan=False) + "\n")
            metrics = summarize(predictions, services)
            roster = {r["session_id"]: r for r in read(dataset / "selection.json")["sessions"]}
            for row in metrics["per_session"]:
                meta = roster[row["session_id"]]
                row.update({k: meta[k] for k in ("day", "traffic", "mix", "condition", "split_group")})
            target = spec["healthy_engineering_reference"]
            for values in metrics["methods"].values():
                values["healthy_reference_targets_met"] = values["false_alarm_fraction_decided"] is not None and values["false_alarm_fraction_decided"] <= target["maximum_false_alarm_fraction_of_decided_system_windows"] and values["decision_coverage"] >= target["minimum_system_decision_coverage"]
            atomic_json(output / "metrics.json", metrics)
            protect_history()
            require(source_hashes() == reg["source_sha256"], "Scoring source changed during evaluation")
            record.update(status="completed", finished_at_utc=utc(), predictions=len(predictions), services=services,
                selected_evaluation_sessions=approved["evaluation"], metrics_sha256=file_hash(output / "metrics.json"))
            inputs.finish(output, record)
        except BaseException as error:
            record.update(status="interrupted" if isinstance(error, KeyboardInterrupt) else "failed", error=str(error))
            atomic_json(output / "manifest.json", record)
            raise
    return verify_evaluation(output)


def verify_evaluation(path):
    path = model_path(path)
    record = inputs.verify_files(path, "bank-two-day-evaluation/1.0", "completed")
    for name, expected in record["frozen_bundles"].items():
        require(file_hash(Path(name) / "manifest.json") == expected, "Frozen evaluated bundle changed")
        verify_bundle(name)
    predictions = [json.loads(line) for line in (path / "predictions.jsonl").read_text(encoding="utf-8").splitlines()]
    require(len(predictions) == record["predictions"] and {r["session_id"] for r in predictions} == set(record["selected_evaluation_sessions"]), "Prediction inventory differs")
    calculated = summarize(predictions, record["services"])
    metrics = read(path / "metrics.json")
    require(file_hash(path / "metrics.json") == record["metrics_sha256"], "Metrics binding differs")
    for method, counts in calculated["methods"].items():
        require(all(metrics["methods"][method][k] == value for k, value in counts.items()), "Reported metrics differ from predictions")
    return {"passed": True, "predictions": len(predictions), "evaluation_sessions": len(record["selected_evaluation_sessions"]),
        "methods": metrics["methods"], "fault_recall_measured": False, "final_test": False, "output": str(path)}


def recover(path):
    path = Path(path).resolve()
    lock = read(inputs.BATCH_LOCK)
    require(lock.get("kind") == "two-day-study" and Path(lock["output_path"]).resolve() == path, "Lock belongs to another operation")
    require(type(lock["pid"]) is int and lock["pid"] > 0 and not process_alive(lock["pid"]), "Offline owner is still alive or unknown")
    require(not inputs.LOCK.exists(), "An experiment lock exists")
    result = {"status": "interrupted", "retry_allowed": False, "output": str(path)}
    if (path / "manifest.json").exists():
        record = read(path / "manifest.json")
        verifiers = {"bank-two-day-inputs/1.0": inputs.verify_inputs, "bank-two-day-model/1.0": verify_bundle,
            "bank-two-day-evaluation/1.0": verify_evaluation}
        if (path / "seal.json").exists() and record["schema"] in verifiers:
            result = verifiers[record["schema"]](path)
        else:
            record.update(status="interrupted", recovered_at_utc=utc())
            atomic_json(path / "manifest.json", record)
    require(read(inputs.BATCH_LOCK) == lock, "Batch owner changed during recovery")
    inputs.BATCH_LOCK.unlink()
    return result
