import copy
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from experiments.fault_plan import file_hash, read
from experiments.fault_processing import COUNT_NAMES, process_study
from experiments.fault_study import EXPECTED_DB
from experiments.protocol import atomic_json
from experiments.tests.test_protocol import unit_directory


class FaultProcessorTests(unittest.TestCase):
    def fixture(self, root):
        study, bundle = root / "study", root / "bundle"
        bundle.mkdir()
        (bundle / "models.joblib").write_bytes(b"frozen weights never loaded by this orchestration test")
        frozen = {"binding": {"bundle_path": str(bundle)}}
        atomic_json(study / "study.json", {"frozen_model": frozen})
        sessions, info = [], []
        for ordinal, rate in enumerate((1, 4, 10, 1, 4, 10), 1):
            run = root / "raw" / str(ordinal)
            atomic_json(run / "manifest.json", {"run_id": str(ordinal)})
            atomic_json(run / "quality.json", {"passed": True})
            atomic_json(study / f"fault-quality-{ordinal:02d}.json", {"measured_requests": 240*rate, "generator_drops": 0, "passed": True})
            sessions.append({"ordinal": ordinal, "run_path": str(run), "scenario": "account-delay" if ordinal < 4 else "transfer-error", "rps": rate})
            info.append({"session_id": "bank:"+str(ordinal), "source": "bank", "role": "test"})
        atomic_json(study / "collection.json", {"sessions": sessions, "database_after_cleanup": EXPECTED_DB})
        checked = {"passed": True, "runs": [row["run_path"] for row in sessions], "collection_sha256": file_hash(study / "collection.json")}
        summaries = []
        for method in ("robust_deviation", "isolation_forest"):
            for session in info:
                counts = {name: 0 for name in COUNT_NAMES}
                counts.update(total_windows=24, abstained_windows=24, positive_windows=6, negative_windows=6,
                              abstained_positive=6, abstained_negative=6, excluded_recovery_or_unknown=12)
                windows = [{"phase": phase, "alarm": None} for phase in ["pre_injection"]*6+["injection_overlap"]*6+["recovery_unknown"]*12]
                summaries.append({"method": method, "session_id": session["session_id"], "system": counts,
                    "system_windows": windows, "service_window_coverage": {"scored": 0, "total": 120},
                    "first_alarm_delay_seconds_from_injection": None, "first_score_opportunity_seconds_from_injection": None,
                    "per_service": {name: copy.deepcopy(counts) for name in ("bank-account", "bank-transfer", "bank-risk", "bank-customer", "bank-gateway")}})
        return study, bundle, frozen, checked, info, {"sessions": summaries}

    def test_all_abstentions_still_produce_technical_acceptance_and_preserve_frozen_bundle(self):
        with unit_directory() as directory:
            root = Path(directory)
            study, bundle, frozen, checked, info, summary = self.fixture(root)
            original = (bundle / "models.joblib").read_bytes()
            prepared, features, evaluation, report = (root / name for name in ("prepared", "features", "evaluation", "report.json"))
            def score(actual_bundle, actual_output, actual_features):
                self.assertEqual((bundle, evaluation, features), (actual_bundle, actual_output, actual_features))
                atomic_json(evaluation / "evaluation.json", summary)
                return {"admission": {"test_sessions": 6, "test_lifecycle_groups": 6}}
            with ExitStack() as stack:
                for target, value in {
                    "experiments.fault_processing.verify_collection": checked,
                    "experiments.fault_processing.frozen_context": frozen,
                    "ml_data.prepare.build": {"sessions": info},
                    "ml_data.prepare.verify_prepared": {"passed": True},
                    "ml_data.features.build_features": {},
                    "ml_data.features.verify_features": {"passed": True},
                    "ml_models.evaluation.verify_evaluation": {"passed": True, "prediction_rows": 1440, "scored_rows": 0, "abstained_rows": 1440}}.items():
                    stack.enter_context(patch(target, return_value=value))
                stack.enter_context(patch("ml_models.evaluation.evaluate_study", side_effect=score))
                stack.enter_context(patch("ml_models.detectors.ServiceDetector.fit", side_effect=AssertionError("no fitting")))
                stack.enter_context(patch("ml_models.detectors.ServiceDetector.calibrate", side_effect=AssertionError("no calibration")))
                proof = process_study(study, root / "prereg-proof", prepared, features, evaluation, report)
            self.assertTrue(proof["passed"])
            self.assertEqual(1440, proof["evaluation"]["abstained_rows"])
            self.assertEqual(0, proof["summaries"]["isolation_forest"]["overall"]["positive_alarm_fraction_including_abstentions"])
            self.assertEqual(6, proof["summaries"]["isolation_forest"]["overall"]["sessions_without_alarm_some_positive_decisions_unavailable"])
            self.assertEqual(original, (bundle / "models.joblib").read_bytes())
            self.assertEqual("completed", read(report.with_suffix(".attempt.json"))["status"])

    def test_non_test_dataset_is_rejected_before_scoring_and_attempt_remains_failed(self):
        with unit_directory() as directory:
            root = Path(directory)
            study, _, _, checked, info, _ = self.fixture(root)
            info[0]["role"] = "train_candidate"
            with patch("experiments.fault_processing.verify_collection", return_value=checked), patch("ml_data.prepare.build", return_value={"sessions": info}), patch("ml_models.evaluation.evaluate_study") as evaluate:
                with self.assertRaisesRegex(ValueError, "six preregistered Bank test"):
                    process_study(study, root / "proof", *(root / name for name in ("prepared", "features", "evaluation", "report.json")))
                evaluate.assert_not_called()
            self.assertEqual("failed", read(root / "report.attempt.json")["status"])

    def test_overlapping_output_directories_are_rejected_before_admission(self):
        with unit_directory() as directory:
            root = Path(directory)
            with patch("experiments.fault_processing.verify_collection") as admit:
                with self.assertRaisesRegex(ValueError, "must not overlap"):
                    process_study(root / "study", root / "proof", root / "prepared", root / "prepared/features", root / "evaluation", root / "report.json")
                admit.assert_not_called()
