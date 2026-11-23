import unittest
from unittest.mock import Mock

from scripts import evaluate_archive_detectors as replay


METHOD = "directional_robust"


def window(index, phase, alarm, delivery=None):
    return {"index": index, "phase": phase, "archived_delivery_unix_ns": str(delivery or 0),
            "methods": {METHOD: {"alarm": alarm, "decided_services": int(alarm is not None),
                                 "services": {"bank-account": {"alarm": alarm}}}}}


class ArchiveDetectorTests(unittest.TestCase):
    def test_missing_windows_break_healthy_alarm_episodes_and_do_not_count_as_clear(self):
        session = {"condition": "control", "windows": [
            window(0, "healthy", True), window(1, "healthy", True), window(2, "healthy", None),
            window(3, "healthy", True), window(4, "healthy", False), window(5, "recovery", True)]}
        result = replay.summarize([session], METHOD)
        self.assertEqual(2, result["healthy_episodes"])
        self.assertEqual(144, result["healthy_episodes_per_hour"])
        self.assertEqual({"windows": 5, "alarms": 3, "decided_windows": 4, "decided_service_windows": 4,
                          "service_windows": 5}, result["healthy"])
        self.assertEqual(0, result["events"])

    def test_event_detection_uses_first_full_intervention_window_and_the_archived_delivery(self):
        session = {"condition": "treatment", "run": "a", "target": "bank-risk", "mix": "balanced",
                   "first_confirmed_hit_unix_ns": str(100 * replay.NS),
                   "windows": [window(0, "boundary", True, 110 * replay.NS),
                               window(1, "intervention", False, 122 * replay.NS),
                               window(2, "intervention", True, 132 * replay.NS),
                               window(3, "intervention", True, 142 * replay.NS)]}
        result = replay.summarize([session], METHOD)
        self.assertEqual((1, 1, 32), (result["events"], result["events_detected"], result["median_archived_delivery_delay_seconds"]))
        self.assertEqual(2, result["event_details"][0]["first_alarm_window"])

    def test_recovery_alarm_keeps_an_undetected_event_in_the_denominator(self):
        session = {"condition": "treatment", "run": "b", "target": "bank-account", "mix": "balanced",
                   "first_confirmed_hit_unix_ns": str(100 * replay.NS),
                   "windows": [window(0, "intervention", None), window(1, "recovery", True)]}
        result = replay.summarize([session], METHOD)
        self.assertEqual((1, 0, None), (result["events"], result["events_detected"], result["median_archived_delivery_delay_seconds"]))

    def test_reference_detector_receives_the_same_features_and_eligibility(self):
        head = {"alarm": None, "threshold": 1, "score": None}
        actual = {"identities": {"implementation": "new", "model": "model"},
                  "services": [{"service": "bank-account", "quality": {"ml_eligible": False},
                                "ml": {"heads": {METHOD: head}}}]}
        archived = {"response": {**actual, "identities": {"implementation": "old", "model": "model"}}}
        inference = Mock()
        inference.analyze.return_value = actual
        reference = Mock()
        reference.predict_one.return_value = {"heads": {"reference_if": head}}
        features = {"cpu_cores": 0.25}
        result = replay.score_window({"services": [{"service": "bank-account", "features": features}]},
                                     archived, inference, {"bank-account": reference})
        reference.predict_one.assert_called_once_with(features, False)
        self.assertIsNone(result["reference_if"]["alarm"])
        self.assertEqual(0, result["reference_if"]["decided_services"])

    def test_error_sensitivity_changes_only_the_error_feature_and_preserves_abstentions(self):
        decided = {"alarm": True, "threshold": 3, "score": 4}
        unknown = {"alarm": None, "threshold": 3, "score": None}
        adjusted = {"alarm": False, "threshold": 3, "score": 2}
        model = Mock()
        model.predict_one.return_value = {"heads": {METHOD: adjusted}}
        missing_model = Mock()
        data = {"services": [{"service": "bank-account", "features": {"cpu_cores": 1, replay.HTTP_ERROR: 0.5}},
                             {"service": "bank-risk", "features": {"cpu_cores": None, replay.HTTP_ERROR: 0.25}}]}
        result = replay.score_without_http_errors(
            data, {METHOD: {"services": {"bank-account": decided, "bank-risk": unknown}}},
            {METHOD: {"bank-account": model, "bank-risk": missing_model}})
        model.predict_one.assert_called_once_with({"cpu_cores": 1, replay.HTTP_ERROR: 0.0}, True)
        missing_model.predict_one.assert_not_called()
        self.assertEqual(1, result[METHOD]["scores_changed"])
        self.assertIsNone(result[METHOD]["alarm"])
