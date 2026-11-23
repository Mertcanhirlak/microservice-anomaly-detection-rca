import unittest

from scripts import evaluate_cpu_alarm_coverage as coverage


def window(index, phase, r2=False, application=False, pressure=False, source=None):
    signals = {"r2": r2, "application": application, "calibrated_pressure": pressure}
    end = (index + 1) * 10**10
    return {"index": index, "phase": phase, "signals": signals, "decisions": coverage.decisions(signals),
            "end_unix_ns": end, "delivered_unix_ns": end + 2 * 10**9, "cpu_source_candidate": source}


class CpuAlarmCoverageTests(unittest.TestCase):
    def test_parallel_channels_preserve_unknowns_and_accept_either_alarm(self):
        self.assertIsNone(window(0, "healthy", pressure=None)["decisions"]["r2_or_pressure"])
        self.assertIs(window(0, "healthy", r2=True, pressure=None)["decisions"]["r2_or_pressure"], True)
        self.assertIs(window(0, "healthy", r2=None, pressure=True)["decisions"]["r2_or_pressure"], True)
        self.assertIs(window(0, "healthy", application=False)["decisions"]["application_or_pressure"], False)

    def test_pair_uses_only_wholly_intervention_windows_and_retains_alarm_source(self):
        comparison = {"comparison_requests": 8, "comparison_p95_ms": 30, "comparison_errors": 0}
        base = {"pair_id": "example", "target": "bank-account", "rate": 8, "mix": "balanced",
                "comparison": comparison}
        control = {**base, "condition": "control", "run": "control"}
        treatment = {**base, "condition": "treatment", "run": "treatment",
                     "intervention": {"active_unix_ns": 11 * 10**9},
                     "windows": [window(0, "healthy", r2=True), window(1, "boundary", r2=True),
                                 window(2, "intervention", application=True),
                                 window(3, "intervention", pressure=True, source="bank-account"),
                                 window(4, "recovery", r2=True)]}
        event, = coverage.paired_events([control, treatment])
        hits = event["first_alarm"]
        self.assertIsNone(hits["r2"])
        self.assertEqual({"index": 2, "window_seconds": 19.0, "delivery_seconds": 21.0,
                          "channels": ["application"], "cpu_source_candidate": None},
                         hits["application_or_pressure"])
        self.assertEqual(["calibrated_pressure"], hits["r2_or_pressure"]["channels"])
        self.assertEqual("bank-account", hits["r2_or_pressure"]["cpu_source_candidate"])
        self.assertEqual(31.0, hits["r2_or_pressure"]["delivery_seconds"])

    def test_healthy_episode_breaks_on_unknowns_gaps_and_capture_boundaries(self):
        first = {"windows": [window(0, "healthy", r2=True), window(1, "healthy", r2=True),
                             window(2, "healthy", pressure=None), window(3, "healthy", r2=True),
                             window(6, "healthy", r2=True), window(7, "boundary", r2=True)]}
        second = {"windows": [window(0, "healthy", r2=True), window(1, "healthy")]}
        summary = coverage.window_summary([first, second], ("healthy", "boundary"))["r2_or_pressure"]
        self.assertEqual({"windows": 7, "alarm": 5, "unknown": 1, "clear": 1}, summary["phases"]["healthy"])
        self.assertEqual(4, summary["healthy_episodes"])
        self.assertAlmostEqual(4 * 3600 / 70, summary["healthy_episodes_per_hour"])
