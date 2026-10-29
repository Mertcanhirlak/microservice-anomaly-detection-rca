import copy
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import joblib
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from experiments.tests.test_protocol import unit_directory
from ml_data.features import KEYS
from ml_models.detectors import ServiceDetector
from ml_models.evaluation import counts, evaluate_study, injection_phase, system_decision, verify_evaluation
from ml_models.study import REPO, fit_study, sha256, verify_study


POLICY = json.loads((REPO / "ml_models/policy.json").read_text())
FEATURE_POLICY = json.loads((REPO / "ml_data/feature_policy.json").read_text())
NAMES = FEATURE_POLICY["bank_candidate_features"]


def training():
    data = np.random.default_rng(13).uniform(.1, .9, (39, 7))
    data[:, 1] *= 100_000_000
    data[:, 4] = 0
    return data


class DetectorTests(unittest.TestCase):
    def test_calibration_cannot_change_train_preprocessing_or_feature_selection(self):
        train = training()
        for method in POLICY["methods"]:
            model = ServiceDetector(method, NAMES, POLICY).fit(train)
            center, scale, variable = model.center.copy(), model.scale.copy(), model.variable.copy()
            model.calibrate(train[:8]+100)
            np.testing.assert_array_equal(center, model.center)
            np.testing.assert_array_equal(scale, model.scale)
            np.testing.assert_array_equal(variable, model.variable)
            self.assertEqual(["trace_error_fraction"], model.metadata()["training_constant_features"])

    def test_baseline_observes_constant_departure_but_if_does_not_invent_a_split(self):
        train = training()
        changed = train[:1].copy()
        changed[:, 4] = 1
        baseline = ServiceDetector("robust_deviation", NAMES, POLICY).fit(train)
        forest = ServiceDetector("isolation_forest", NAMES, POLICY).fit(train)
        self.assertGreater(baseline.score(changed)[0], baseline.score(train[:1])[0])
        np.testing.assert_array_equal(forest.score(changed), forest.score(train[:1]))
        self.assertEqual(39, forest.forest.max_samples_)

    def test_threshold_is_validation_max_strict_and_ties_are_conservative(self):
        train = training()
        model = ServiceDetector("robust_deviation", NAMES, POLICY).fit(train).calibrate(np.repeat(train[:1], 8, axis=0))
        _, alarms, tails = model.decisions(train[:1])
        self.assertFalse(alarms[0])
        self.assertEqual(1, tails[0])
        changed = train[:1].copy()
        changed[:, 4] = 1
        _, alarms, tails = model.decisions(changed)
        self.assertTrue(alarms[0])
        self.assertAlmostEqual(1/9, tails[0])

    def test_if_is_deterministic_and_never_uses_builtin_predict(self):
        train = training()
        a = ServiceDetector("isolation_forest", NAMES, POLICY).fit(train).calibrate(train[:8])
        b = ServiceDetector("isolation_forest", NAMES, POLICY).fit(train).calibrate(train[:8])
        with patch.object(a.forest, "predict", side_effect=AssertionError("Built-in threshold used")):
            np.testing.assert_array_equal(a.decisions(train[:4])[0], b.decisions(train[:4])[0])
        self.assertTrue(np.all(a.score(train) >= 0))

    def test_invalid_input_and_insufficient_partitions_fail_closed(self):
        train = training()
        for values in (train[:29], np.full((39, 7), np.nan), train[:, :6]):
            with self.assertRaises(ValueError):
                ServiceDetector("robust_deviation", NAMES, POLICY).fit(values)
        model = ServiceDetector("robust_deviation", NAMES, POLICY).fit(train)
        with self.assertRaises(ValueError):
            model.calibrate(train[:7])
        with self.assertRaises(ValueError):
            ServiceDetector("isolation_forest", NAMES, POLICY).fit(np.ones((39, 7)))


class EvaluationTests(unittest.TestCase):
    def test_phase_boundaries_and_recovery_are_explicit(self):
        label = {"inject_start_unix_ns": 40, "inject_end_unix_ns": 70}
        self.assertEqual("pre_injection", injection_phase(label, 30, 40))
        self.assertEqual("injection_overlap", injection_phase(label, 40, 50))
        self.assertEqual("injection_overlap", injection_phase(label, 60, 70))
        self.assertEqual("recovery_unknown", injection_phase(label, 70, 80))
        self.assertEqual("unknown", injection_phase({}, 40, 50))

    def test_missing_service_prevents_a_healthy_decision_but_not_an_observed_alarm(self):
        rows = [{"service": "a", "alarm": False}, {"service": "b", "alarm": None}]
        self.assertIsNone(system_decision(rows, ["a", "b"]))
        rows[0]["alarm"] = True
        self.assertIs(system_decision(rows, ["a", "b"]), True)
        rows[0]["alarm"], rows[1]["alarm"] = False, False
        self.assertIs(system_decision(rows, ["a", "b"]), False)

    def test_abstentions_are_not_removed_from_end_to_end_positive_denominator(self):
        result = counts([{"phase": "injection_overlap", "alarm": True},
            {"phase": "injection_overlap", "alarm": None}, {"phase": "healthy_control", "alarm": False},
            {"phase": "recovery_unknown", "alarm": True}])
        self.assertEqual(2, result["positive_windows"])
        self.assertEqual(1, result["abstained_positive"])
        self.assertEqual(.5, result["positive_alarm_fraction_including_abstentions"])
        self.assertEqual(0, result["false_positive"])
        self.assertEqual(1, result["excluded_recovery_or_unknown"])


class BundleTests(unittest.TestCase):
    def fixture(self, root):
        features = root / "features"
        features.mkdir()
        feature_policy = copy.deepcopy(FEATURE_POLICY)
        feature_policy["bank_services"] = ["bank-account"]
        (features / "manifest.json").write_text(json.dumps({"schema": POLICY["feature_schema"], "policy": feature_policy}))
        train = training()
        tables = {}
        for role, values in (("train", train), ("validation", train[:8]), ("test", train[:3])):
            keys = [{"session_id": role, "service": "bank-account", "window_index": index, "asof_unix_ns": 100+index*10}
                for index in range(len(values))]
            tables[role] = (pa.Table.from_pydict({name: values[:, i] for i, name in enumerate(NAMES)}),
                pa.Table.from_pylist(keys, schema=pa.schema(KEYS)))
        windows = [{**key, "source": "bank", "partition": "test", "window_start_unix_ns": key["asof_unix_ns"]-10,
            "eligible_for_bank_scoring": True, "quality_json": "{}"} for key in tables["test"][1].to_pylist()]
        pq.write_table(pa.Table.from_pylist(windows), features / "windows.parquet")
        labels = [{**key, "partition": "test", "root_service": None, "fault_type": None,
            "healthy_control": True, "inject_start_unix_ns": None, "inject_end_unix_ns": None} for key in tables["test"][1].to_pylist()]
        (features / "evaluation-labels.jsonl").write_text("".join(json.dumps(row)+"\n" for row in labels))
        return features, tables

    def test_fit_reads_only_train_validation_and_labels_cannot_change_frozen_models(self):
        with unit_directory() as directory:
            root = Path(directory)
            features, tables = self.fixture(root)
            calls = []
            def load(path, partition, service):
                calls.append(partition)
                if partition == "test":
                    raise AssertionError("Test X read during fit")
                return tables[partition]
            with patch("ml_models.study.verify_features"), patch("ml_models.study.bank_partition", side_effect=load):
                record = fit_study(features, root / "model-a")
                (features / "evaluation-labels.jsonl").write_text("label canary 999999")
                second = fit_study(features, root / "model-b")
            self.assertEqual(["train", "validation", "train", "validation"], calls)
            self.assertEqual("frozen", record["status"])
            self.assertEqual(record["services"], second["services"])
            self.assertEqual(sha256(root / "model-a/models.joblib"), sha256(root / "model-b/models.joblib"))
            self.assertTrue(verify_study(root / "model-a")["passed"])

    def test_checksum_tampering_is_rejected_before_deserialization(self):
        with unit_directory() as directory:
            root = Path(directory)
            features, tables = self.fixture(root)
            with patch("ml_models.study.verify_features"), patch("ml_models.study.bank_partition", side_effect=lambda p, role, service: tables[role]):
                fit_study(features, root / "model")
            with (root / "model/models.joblib").open("ab") as file:
                file.write(b"tamper")
            with patch("ml_models.evaluation.joblib.load", side_effect=AssertionError("Deserialized before integrity check")):
                with self.assertRaisesRegex(ValueError, "checksum"):
                    evaluate_study(root / "model", root / "evaluation")

    def test_evaluation_does_not_change_frozen_bundle_and_labels_do_not_change_scores(self):
        with unit_directory() as directory:
            root = Path(directory)
            features, tables = self.fixture(root)
            with patch("ml_models.study.verify_features"), patch("ml_models.study.bank_partition", side_effect=lambda p, role, service: tables[role]):
                fit_study(features, root / "model")
            frozen = sha256(root / "model/manifest.json")
            with patch("ml_models.evaluation.verify_features"), patch("ml_models.evaluation.bank_partition", side_effect=lambda p, role, service: tables[role]):
                evaluate_study(root / "model", root / "eval-a")
                labels = [json.loads(line) for line in (features / "evaluation-labels.jsonl").read_text().splitlines()]
                for row in labels:
                    row.update(healthy_control=False, root_service="canary", fault_type="canary", inject_start_unix_ns=0, inject_end_unix_ns=1000)
                (features / "evaluation-labels.jsonl").write_text("".join(json.dumps(row)+"\n" for row in labels))
                evaluate_study(root / "model", root / "eval-b")
            self.assertEqual(frozen, sha256(root / "model/manifest.json"))
            self.assertEqual(sha256(root / "eval-a/predictions.json"), sha256(root / "eval-b/predictions.json"))
            self.assertTrue(verify_evaluation(root / "eval-b")["passed"])

    def test_existing_output_and_overlapping_fit_roles_are_rejected(self):
        with unit_directory() as directory:
            root = Path(directory)
            features, tables = self.fixture(root)
            tables["validation"] = (tables["validation"][0], tables["train"][1].slice(0, 8))
            with patch("ml_models.study.verify_features"), patch("ml_models.study.bank_partition", side_effect=lambda p, role, service: tables[role]):
                with self.assertRaisesRegex(ValueError, "overlap"):
                    fit_study(features, root / "model")
                with self.assertRaisesRegex(ValueError, "new output"):
                    fit_study(features, root / "model")


if __name__ == "__main__":
    unittest.main()
