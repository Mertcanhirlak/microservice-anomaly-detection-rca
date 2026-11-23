from pathlib import Path
import unittest
from unittest.mock import patch

from scripts import continue_account_cpu_repeat as continuation
from scripts.evaluate_account_cpu_nominal import POLICIES, workload_summary


class AccountCpuNominalTests(unittest.TestCase):
    def test_nominal_episode_counts_preserve_sessions_gaps_and_unknowns(self):
        def window(index, flag, context="after_first_minute"):
            return {"index": index, "decisions": dict.fromkeys(POLICIES, flag),
                    "cpu": {"context": context, "persistent_score": .02 if flag else None if flag is None else 0}}

        first = {"windows": [window(5, True, "first_minute"), window(6, True), window(7, None),
                             window(8, True), window(9, True), window(11, True)]}
        second = {"windows": [window(6, True), window(7, True), window(8, False)]}
        summary = workload_summary([first, second], "after_first_minute")
        results = summary["decisions"]["candidate_account_pressure"]
        self.assertEqual({"alarm": 6, "clear": 1, "unknown": 1, "episodes": 4, "episodes_per_hour": 180.0},
                         results)
        self.assertEqual(80, summary["wall_seconds"])

    def test_nominal_continuation_requires_dispatch_drops_above_the_bound(self):
        audit = {"passed": False, "cpu": {"errors": ["unexpected_request_or_response"], "invalid_sequences": [4],
                                         "planned_requests": 2, "observed_requests": 2},
                 "base": {"integrity_passed": True, "status": "failed", "errors": ["load_generator_dropped_requests"]},
                 "counter": {"passed": True}, "replay": {"passed": True}, "issues": [], "live_status": "completed_session"}
        config = {"fault": None, "max_dispatch_lag_ms": 250}
        good = {"seq": 3, "outcome": "http", "http_status": 200}
        drop = {"seq": 4, "outcome": "generator_drop", "reason": "dispatch_lag", "offset_ns": 5,
                "dispatch_lag_ns": 251_000_000, "dispatch_timing": {}}
        with patch.object(continuation.live, "lines", return_value=[good, drop]):
            self.assertEqual(4, continuation.nominal_dispatch_losses(Path("run"), audit, config)[0]["seq"])
        with patch.object(continuation.live, "lines", return_value=[good, {**drop, "dispatch_lag_ns": 250_000_000}]):
            with self.assertRaisesRegex(ValueError, "verified nominal dispatch losses"):
                continuation.nominal_dispatch_losses(Path("run"), audit, config)
