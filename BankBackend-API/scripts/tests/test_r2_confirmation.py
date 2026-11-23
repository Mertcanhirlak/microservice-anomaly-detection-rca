from types import SimpleNamespace
import unittest

from scripts import evaluate_r2_confirmation as diagnostic


class R2ConfirmationTests(unittest.TestCase):
    def test_missing_confirmation_remains_unknown_and_raw_clear_remains_clear(self):
        self.assertEqual(dict.fromkeys(diagnostic.POLICIES, None), diagnostic.service_choices(None, True, True, True))
        self.assertEqual(dict.fromkeys(diagnostic.POLICIES, False), diagnostic.service_choices(False, True, True, True))
        self.assertEqual({"raw_r2": True, "same_service_application": None,
                          "current_feature_or_service_confirmation": None}, diagnostic.service_choices(True, False, None, False))
        self.assertEqual({"raw_r2": True, "same_service_application": False,
                          "current_feature_or_service_confirmation": True}, diagnostic.service_choices(True, True, False, None))

    def test_frozen_directional_max_and_strict_threshold(self):
        model = SimpleNamespace(names=("cpu_cores", "history_trace_latency_p50_seconds"), threshold=5,
                                base=SimpleNamespace(center=(1, 10), scale=(.1, 2)),
                                definition={"directions": {"cpu_cores": "absolute", "history_trace_latency_p50_seconds": "positive_part"}})
        values = {"cpu_cores": .5, "history_trace_latency_p50_seconds": 22}
        self.assertEqual(["history_trace_latency_p50_seconds"], diagnostic.exceedances(model, values, {"score": 6, "threshold": 5, "alarm": True}))
        with self.assertRaisesRegex(ValueError, "differs from archive"):
            diagnostic.exceedances(model, values, {"score": 5, "threshold": 5, "alarm": False})
        self.assertEqual([], diagnostic.exceedances(model, {}, {"score": None, "threshold": 5, "alarm": None}))

    def test_summary_preserves_window_coverage_and_detects_delayed_event(self):
        def window(index, phase, states):
            return {"index": index, "phase": phase, "decisions": dict(zip(diagnostic.POLICIES, states, strict=True)),
                    "delivered_unix_ns": (index + 1) * 10**10}

        run = {"run": "synthetic-run", "target": "bank-risk", "condition": "treatment", "first_confirmed_hit_ns": 2 * 10**10,
               "windows": [window(0, "healthy", (True, None, False)), window(1, "healthy", (True, False, False)),
                           window(2, "intervention", (True, False, True)), window(3, "intervention", (True, True, True))]}
        summary = diagnostic.summarize([run])
        self.assertEqual(1, summary["raw_r2"]["healthy_episodes"])
        supported = summary["same_service_application"]
        self.assertEqual({"windows": 2, "alarm": 0, "unknown": 1}, supported["phases"]["healthy"])
        self.assertEqual((1, 1, 0), (supported["detected"], supported["delayed_raw_events"], supported["missed_raw_events"]))
        self.assertEqual(20.0, supported["outcomes"][0]["delivery_seconds"])
