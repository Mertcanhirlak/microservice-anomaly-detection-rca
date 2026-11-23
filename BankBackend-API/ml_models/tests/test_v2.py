import copy
import json
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from experiments.protocol import atomic_json, digest
from experiments.tests.test_protocol import unit_directory
from ml_models.detectors import ServiceDetector
from ml_models.v2_detectors import V2ServiceDetector, backbone_policy, combine_decisions, guard_eligibility
from ml_models import v2_training as training


def spec():
    return json.loads(Path(training.SPEC).read_text(encoding="utf-8"))


def values(n=40):
    config = spec()
    row = [.01, 100*1024**2, 4., .05, 0., .01, .05]
    return np.tile(row, (n, 1)), config, config["features"]["allowlist"]


def window(sid, role, n, complete=True):
    return {"session_id": sid, "service": "svc", "window_index": n, "asof_unix_ns": (n+1)*100,
        "partition": role, "eligible_for_bank_fitting": complete and role == "train",
        "eligible_for_bank_scoring": complete, "maximum_used_unix_ns": (n+1)*100-1,
        "quality_json": json.dumps({"instances": ["one"], "issues": {},
            "counts": {"trace_latency_p50_seconds": 2, "trace_error_fraction": 2},
            "last": {"trace": (n+1)*100-1, "trace_error_fraction": (n+1)*100-1}})}


class V2DetectorTests(unittest.TestCase):
    def calibrated(self, method):
        x, config, names = values()
        # IF needs genuine training variation; the other six columns remain constant.
        x[:, 0] += np.linspace(0, .001, len(x))
        val = x[:10]
        guards = {"current_latency_upper": val[:, 3], "current_error_upper": val[:, 4]}
        return V2ServiceDetector(method, names, config).fit(x).calibrate(val, guards if method == "hybrid_if_guards" else None), x, val

    def test_references_match_unmodified_v1_math(self):
        for method, old in (("reference_robust", "robust_deviation"), ("reference_if", "isolation_forest")):
            with self.subTest(method=method):
                detector, x, val = self.calibrated(method)
                reference = ServiceDetector(old, detector.names, backbone_policy(detector.spec)).fit(x).calibrate(val)
                np.testing.assert_array_equal(reference.score(val), detector.score_complete(val))
                self.assertEqual(reference.threshold, detector.threshold)

    def test_latency_drop_has_no_directional_contribution_but_increase_does(self):
        x, config, names = values()
        a = V2ServiceDetector("reference_robust", names, config).fit(x).calibrate(x[:8])
        b = V2ServiceDetector("directional_robust", names, config).fit(x).calibrate(x[:8])
        low, high = x[:1].copy(), x[:1].copy()
        low[:, [3, 6]], high[:, [3, 6]] = .001, .2
        self.assertGreater(a.score_complete(low)[0], 1)
        self.assertEqual(0, b.score_complete(low)[0])
        self.assertGreater(b.score_complete(high)[0], 1)
        self.assertEqual(b.threshold, max(b.validation_scores))

    def test_constant_training_error_is_kept_by_guard_but_removed_from_if(self):
        detector, x, _ = self.calibrated("hybrid_if_guards")
        self.assertIn("trace_error_fraction", detector.metadata()["training_constant_features"])
        self.assertNotIn("trace_error_fraction", detector.metadata()["used_features"])
        row = dict(zip(detector.names, x[0]))
        row["trace_error_fraction"] = .1
        row["history_trace_latency_p50_seconds"] = None
        result = detector.predict_one(row, False, {head: True for head in detector.guards})
        self.assertTrue(result["alarm"])
        self.assertIn("current_error_upper", result["triggered_heads"])
        self.assertIsNone(result["heads"]["reference_if"]["alarm"])

    def test_partial_silence_is_unknown_and_threshold_equality_is_not_alarm(self):
        detector, x, _ = self.calibrated("hybrid_if_guards")
        row = dict(zip(detector.names, x[0]))
        row["history_trace_latency_p50_seconds"] = None
        result = detector.predict_one(row, False, {head: True for head in detector.guards})
        self.assertIsNone(result["alarm"])
        self.assertFalse(result["heads"]["current_error_upper"]["alarm"])
        self.assertFalse(result["heads"]["current_latency_upper"]["alarm"])
        self.assertEqual([False, None, True], [combine_decisions([False, False]), combine_decisions([False, None]), combine_decisions([True, None])])

    def test_all_missing_stays_unknown_and_bad_finite_input_is_rejected(self):
        detector, x, _ = self.calibrated("hybrid_if_guards")
        missing = dict.fromkeys(detector.names)
        self.assertIsNone(detector.predict_one(missing, False, {h: False for h in detector.guards})["alarm"])
        with self.assertRaisesRegex(ValueError, "finite"):
            detector.predict_one(missing, True, {h: False for h in detector.guards})
        with self.assertRaisesRegex(ValueError, "availability"):
            detector.predict_one(dict(zip(detector.names, x[0])), True, {})

    def test_calibration_does_not_refit_training_statistics_and_requires_both_heads(self):
        detector, x, val = self.calibrated("hybrid_if_guards")
        before = detector.base.center.copy(), detector.base.scale.copy(), detector.base.variable.copy()
        detector.calibrate(val*2, {"current_latency_upper": np.full(8, 1.), "current_error_upper": np.full(8, .2)})
        for first, last in zip(before, (detector.base.center, detector.base.scale, detector.base.variable)):
            np.testing.assert_array_equal(first, last)
        self.assertEqual(20, detector.guards["current_error_upper"]["threshold"])
        with self.assertRaisesRegex(ValueError, "Both registered"):
            detector.calibrate(val, {})
        self.assertEqual(2, len(detector.guards))
        with self.assertRaisesRegex(ValueError, "Too few guard"):
            detector.calibrate(val, {h: [0.] for h in detector.guards})

    def test_guards_reject_future_status_gaps_and_instance_changes_without_requiring_history(self):
        w = window("validation", "validation", 1, complete=False)
        w["quality"] = json.loads(w["quality_json"])
        row = {"trace_latency_p50_seconds": .02}
        self.assertTrue(guard_eligibility(w, row, "trace_latency_p50_seconds")[0])
        mutations = [lambda r: r.update(maximum_used_unix_ns=201),
            lambda r: r["quality"]["instances"].append("two"),
            lambda r: r["quality"]["issues"].update(counter_reset=1),
            lambda r: r["quality"]["counts"].update(trace_error_fraction=1),
            lambda r: r["quality"]["last"].update(trace=201)]
        for change in mutations:
            bad = copy.deepcopy(w)
            change(bad)
            self.assertFalse(guard_eligibility(bad, row, "trace_latency_p50_seconds")[0])


class V2TrainingTests(unittest.TestCase):
    def inputs(self, root):
        root = Path(root)
        config = spec()
        names = config["features"]["allowlist"]
        rows, windows = [], []
        for sid, role, nrows in (("train", "train", 40), ("validation", "validation", 10), ("development", "development_only", 3)):
            for n in range(nrows):
                w = window(sid, role, n, complete=not (role == "validation" and n == 9))
                r = {k: w[k] for k in training.KEYS}
                r.update(dict(zip(names, [.01+n*.0001, 100.*1024**2, 4., .05, 0., .01, None if role == "validation" and n == 9 else .05])))
                if role == "development_only":
                    r.update({name: float("nan") for name in names})
                rows.append(r)
                windows.append(w)
        pq.write_table(pa.Table.from_pylist(windows), root / "windows.parquet")
        pq.write_table(pa.Table.from_pylist(rows), root / "bank-matrix.parquet")
        approved = {"train": {"train"}, "validation": {"validation"}}
        return config, approved, training.load_service_inputs(root, "svc", names, approved)

    def test_loader_filters_development_numbers_and_preserves_partial_validation_for_guards(self):
        with unit_directory() as directory:
            config, _, data = self.inputs(directory)
            self.assertEqual((40, 9), (len(data["train"]["keys"]), len(data["validation"]["keys"])))
            self.assertEqual({"train"}, {r["session_id"] for r in data["train"]["keys"]})
            self.assertTrue(all(np.isfinite(data[role]["values"]).all() for role in ("train", "validation")))
            self.assertEqual({10}, {len(d["keys"]) for d in data["guards"].values()})

    def test_loader_refuses_cross_role_identity_and_future_metadata(self):
        with unit_directory() as directory:
            config, approved, _ = self.inputs(directory)
            approved["train"] = {"validation"}
            with self.assertRaisesRegex(ValueError, "registered roles"):
                training.load_service_inputs(Path(directory), "svc", config["features"]["allowlist"], approved)
            approved = {"train": {"train"}, "validation": {"validation"}}
            file = Path(directory) / "windows.parquet"
            rows = pq.read_table(file).to_pylist()
            rows[0]["maximum_used_unix_ns"] = rows[0]["asof_unix_ns"]+1
            pq.write_table(pa.Table.from_pylist(rows), file)
            with self.assertRaisesRegex(ValueError, "Future"):
                training.load_service_inputs(Path(directory), "svc", config["features"]["allowlist"], approved)

    def test_registered_numeric_binding_rejects_value_and_key_changes(self):
        with unit_directory() as directory:
            config, _, data = self.inputs(directory)
            expected = self.expected(data, config)
            training.check_registered_matrices(data, expected, config["features"]["allowlist"])
            data["train"]["values"][0][0] += 1
            with self.assertRaisesRegex(ValueError, "differ from protocol"):
                training.check_registered_matrices(data, expected, config["features"]["allowlist"])

    def expected(self, data, config):
        result = {"service": "svc", "validation_current_head_rows": {h: len(d["keys"]) for h, d in data["guards"].items()}}
        for role in ("train", "validation"):
            result.update({role+"_rows": len(data[role]["keys"]), role+"_keys_sha256": digest(data[role]["keys"]),
                role+"_numeric_input_sha256": digest([dict(zip(config["features"]["allowlist"], row)) for row in data[role]["values"]])})
        return result

    def test_real_fit_seal_roundtrip_never_reads_labels_or_development_and_refuses_overwrite(self):
        with unit_directory() as directory, ExitStack() as patches:
            root = Path(directory)
            features = root / "features"
            features.mkdir()
            config, approved, data = self.inputs(features)
            reg = {"revision": config["revision"], "protocol_sha256": training.file_hash(training.SPEC),
                "input_bindings_sha256": {}, "remaining_before_final_freeze": ["more data"],
                "per_service_readiness": [self.expected(data, config)]}
            reg_path = root / "registration.json"
            atomic_json(reg_path, reg)
            context = {"spec": config, "registration": reg, "registration_path": reg_path,
                "dataset": root, "features": {"policy": {"bank_services": ["svc"]}}, "approved": approved}
            patches.enter_context(patch.object(training, "MODELS", root / "models"))
            patches.enter_context(patch.object(training, "LOCK", root / "control/experiment.lock"))
            patches.enter_context(patch.object(training, "BATCH_LOCK", root / "control/fault-study.lock"))
            patches.enter_context(patch.object(training, "registered_inputs", return_value=context))
            patches.enter_context(patch.object(training, "protected_v1", return_value={}))
            output = root / "models/first"
            original_read = Path.read_text
            def no_labels(path, *args, **kwargs):
                if path.name in {"evaluation-labels.jsonl", "incidents.jsonl"}:
                    raise AssertionError("Labels entered fit")
                return original_read(path, *args, **kwargs)
            with patch.object(Path, "read_text", no_labels), patch("builtins.print"):
                checked = training.fit_v2(output, reg_path)
            self.assertEqual((True, 4, 40, 9), (checked["passed"], checked["models"], checked["unique_training_vectors"], checked["unique_full_vector_validation"]))
            self.assertFalse(training.BATCH_LOCK.exists())
            with patch.object(training.joblib, "load", side_effect=AssertionError("Unsafe deserialization in verify")):
                self.assertTrue(training.verify_v2(output)["passed"])
            with self.assertRaisesRegex(ValueError, "already exists"):
                training.fit_v2(output, reg_path)
            (output / "models.joblib").write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "checksum"):
                training.verify_v2(output)

    def test_foreign_or_live_owner_is_never_deleted_and_dead_owner_preserves_partial_fit(self):
        with unit_directory() as directory, ExitStack() as patches:
            root = Path(directory)
            patches.enter_context(patch.object(training, "MODELS", root / "models"))
            patches.enter_context(patch.object(training, "LOCK", root / "control/experiment.lock"))
            patches.enter_context(patch.object(training, "BATCH_LOCK", root / "control/fault-study.lock"))
            output = root / "models/partial"
            owner = {"kind": "v2-training", "pid": 123, "output_path": str(output)}
            atomic_json(training.BATCH_LOCK, owner)
            with self.assertRaisesRegex(ValueError, "owns the environment"):
                with training.offline_owner(output):
                    self.fail("Entered a foreign batch")
            with patch.object(training, "process_alive", return_value=True), self.assertRaisesRegex(ValueError, "still alive"):
                training.recover_v2(output)
            self.assertEqual(owner, training.read(training.BATCH_LOCK))
            atomic_json(output / "manifest.json", {"status": "fitting"})
            with patch.object(training, "process_alive", return_value=False):
                result = training.recover_v2(output)
            self.assertFalse(result["retry_allowed"])
            self.assertEqual("interrupted", training.read(output / "manifest.json")["status"])
            self.assertFalse(training.BATCH_LOCK.exists())


if __name__ == "__main__":
    unittest.main()
