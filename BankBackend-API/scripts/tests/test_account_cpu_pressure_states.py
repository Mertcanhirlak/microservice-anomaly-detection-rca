import unittest

from scripts import evaluate_account_cpu_pressure_states as states


def window(index, state, phase="intervention"):
    return {"index": index, "state": state, "phase": phase, "delivered_unix_ns": (index + 2) * states.WIDTH,
            "cpu": {"context": states.CONTEXT, "persistent_score": .006 if state == "confirmed" else None}}


class AccountCpuPressureStatesTests(unittest.TestCase):
    def test_thresholds_map_to_distinct_states_and_validate_nesting(self):
        def decision(early, confirmed):
            return states.pressure_state({"zero_account_pressure": early, "positive_account_pressure": confirmed})

        self.assertEqual("clear", decision(False, False))
        self.assertEqual("early", decision(True, False))
        self.assertEqual("confirmed", decision(True, True))
        self.assertEqual("unknown", decision(None, None))
        for invalid in ((False, True), (True, None), (None, False)):
            with self.assertRaisesRegex(ValueError, "incompatible decisions"):
                decision(*invalid)

    def test_confirmation_within_one_pressure_episode_retains_the_actual_lead(self):
        windows = [window(i, state) for i, state in enumerate(("clear", "early", "early", "confirmed", "early"))]
        result = states.summarize_event(windows, states.WIDTH)
        self.assertEqual(20.0, result["early_lead_seconds"])
        self.assertTrue(result["same_pressure_episode"])
        self.assertEqual("early", result["first_pressure_signal"]["state"])
        self.assertEqual("confirmed", result["first_confirmation"]["state"])
        self.assertEqual(4, result["pressure_episodes"][0]["last"])

    def test_clear_missing_and_unobserved_windows_break_series(self):
        for separator in ("clear", "unknown", None):
            with self.subTest(separator=separator):
                rows = [window(0, "early"), window(2, "confirmed")]
                if separator is not None:
                    rows.insert(1, window(1, separator))
                out = states.summarize_event(rows, 0)
                self.assertFalse(out["same_pressure_episode"])
                self.assertEqual(2, len(out["pressure_episodes"]))
                self.assertIsNone(out["pressure_episodes"][0]["first_confirmation"])

    def test_summary_counts_confirmed_series_without_merging_captures(self):
        first = {"windows": [window(i, state, "healthy") for i, state in
                             enumerate(("early", "confirmed", "early", "confirmed", "unknown", "early"))]}
        second = {"windows": [window(6, "early", "healthy"), window(7, "confirmed", "recovery")]}
        report = states.summarize([first, second], "healthy", after_minute=True)
        self.assertEqual({"clear": 0, "early": 4, "confirmed": 2, "unknown": 1}, report["states"])
        self.assertEqual(3, report["pressure_episodes"])
        self.assertEqual(2, report["early_only_pressure_episodes"])
        self.assertEqual(2, report["confirmation_series"])
