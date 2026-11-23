import copy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from ml_api.inference import FrozenInference, RequestError

EXAMPLE = Path(__file__).resolve().parents[2] / "assets/ml-api-example.json"


class InferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = FrozenInference()

    def setUp(self):
        self.payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))

    def account(self):
        return next(r for r in self.payload["services"] if r["service"] == "bank-account")

    def test_known_window_computes_alarms_and_account_source(self):
        result = self.engine.analyze(self.payload)
        self.assertTrue(result["evidence"]["signals"]["application"])
        self.assertTrue(result["evidence"]["signals"]["calibrated_pressure"])
        self.assertEqual("bank-account", result["evidence"]["application_source_candidate"])
        self.assertEqual(5, result["coverage"]["ml_decided_services"])

    def test_request_does_not_accept_ground_truth_or_precomputed_alarm(self):
        for key in ("target", "fault", "phase", "alarm", "model_bundle"):
            with self.subTest(key=key), self.assertRaises(RequestError):
                self.engine.analyze({**self.payload, key: "bank-account"})

    def test_future_observation_is_rejected(self):
        asof = int(self.payload["reference_start_unix_ns"]) + (self.payload["window_index"] + 1) * 10**10
        self.account()["quality"]["last"]["cpu_cores"] = str(asof + 1)
        with self.assertRaisesRegex(RequestError, "Future"):
            self.engine.analyze(self.payload)

    def test_current_window_cannot_be_used_as_history(self):
        asof = int(self.payload["reference_start_unix_ns"]) + (self.payload["window_index"] + 1) * 10**10
        self.account()["quality"]["last"]["history_cpu_cores"] = str(asof)
        with self.assertRaisesRegex(RequestError, "Historical"):
            self.engine.analyze(self.payload)

    def test_missing_cpu_preserves_application_alarm(self):
        for row in self.payload["services"]:
            row["cpu"] = {}
        result = self.engine.analyze(self.payload)
        self.assertTrue(result["evidence"]["signals"]["application"])
        self.assertIsNone(result["evidence"]["signals"]["calibrated_pressure"])
        self.assertIsNone(result["evidence"]["application_source_candidate"])

    def test_missing_service_and_empty_request_remain_unknown(self):
        self.payload["services"] = []
        result = self.engine.analyze(self.payload)
        self.assertEqual(0, result["coverage"]["received_services"])
        self.assertTrue(all(v is None for v in result["evidence"]["signals"].values()))

    def test_missing_ml_feature_preserves_current_application_evidence(self):
        self.account()["features"]["history_cpu_cores"] = None
        result = self.engine.analyze(self.payload)
        account = next(r for r in result["services"] if r["service"] == "bank-account")
        self.assertIsNone(account["ml"]["alarm"])
        self.assertTrue(result["evidence"]["signals"]["application"])

    def test_duplicate_service_and_unknown_features_are_rejected(self):
        duplicate = copy.deepcopy(self.payload)
        duplicate["services"][1] = duplicate["services"][0]
        with self.assertRaises(RequestError):
            self.engine.analyze(duplicate)
        self.account()["features"]["fault_target"] = 1
        with self.assertRaises(RequestError):
            self.engine.analyze(self.payload)

    def test_cpu_restart_or_gap_breaks_two_window_evidence(self):
        for change in ({"previous_generation": "restarted"}, {"previous_asof_unix_ns": "1"}):
            payload = copy.deepcopy(self.payload)
            next(r for r in payload["services"] if r["service"] == "bank-account")["cpu"].update(change)
            account = next(r for r in self.engine.analyze(payload)["services"] if r["service"] == "bank-account")
            self.assertIsNone(account["cpu"]["alarm"])
            self.assertIsNone(account["cpu"]["persistent_score"])

    def test_sixty_second_context_reset_is_server_derived(self):
        self.payload["window_index"] = 6
        self.payload["reference_start_unix_ns"] = str(int(self.payload["reference_start_unix_ns"]) + 10**10)
        account = next(r for r in self.engine.analyze(self.payload)["services"] if r["service"] == "bank-account")
        self.assertEqual("after_first_minute", account["cpu"]["context"])
        self.assertIsNone(account["cpu"]["persistent_score"])
        self.assertIn("fixed_context_reset", account["cpu"]["availability_notes"])

    def test_nan_boolean_and_huge_numbers_are_rejected(self):
        for value in (float("nan"), float("inf"), True, 10**500, -(10**500)):
            self.account()["features"]["cpu_cores"] = value
            with self.subTest(value=str(value)[:20]), self.assertRaises(RequestError):
                self.engine.analyze(self.payload)

    def test_nanosecond_timestamps_cannot_be_rounded_floats(self):
        self.payload["reference_start_unix_ns"] = float(self.payload["reference_start_unix_ns"])
        with self.assertRaises(RequestError):
            self.engine.analyze(self.payload)

    def test_changed_artifact_is_rejected_before_deserialization(self):
        with patch("ml_api.inference.inputs.file_hash", return_value="changed"), patch("ml_api.inference.joblib.load") as load:
            with self.assertRaisesRegex(ValueError, "Frozen deployment"):
                FrozenInference()
            load.assert_not_called()
