import unittest
from unittest.mock import patch

from scripts import evaluate_account_cpu_threshold as diagnostic


class AccountCpuThresholdTests(unittest.TestCase):
    def test_first_minute_and_missing_scores_preserve_frozen_decisions(self):
        def window(index, context, score):
            return {"index": index, "cpu": {"context": context, "threshold": .16,
                                           "persistent_score": score, "alarm": None if score is None else score > .16}}

        windows = [window(0, "first_minute", .04), window(6, diagnostic.CONTEXT, None),
                   window(7, diagnostic.CONTEXT, .003), window(8, diagnostic.CONTEXT, .004)]
        with patch.object(diagnostic, "account_windows", return_value=iter(windows)):
            rows = diagnostic.score_windows({}, {"candidate_threshold": .003, "frozen_threshold": .16})
        self.assertEqual([False, None, False, True], [row["decisions"]["positive_account_pressure"] for row in rows])
        self.assertEqual([False, None, True, True], [row["decisions"]["zero_account_pressure"] for row in rows])

    def test_healthy_counts_do_not_merge_runs_or_use_treatment_windows(self):
        def window(index, flag, phase="healthy"):
            return {"index": index, "phase": phase, "cpu": {"context": diagnostic.CONTEXT, "persistent_score": .02},
                    "decisions": dict.fromkeys(diagnostic.POLICIES, flag)}

        series = [[window(0, True), window(1, True), window(2, True, "intervention"), window(3, True)],
                  [window(4, True), window(5, None)]]
        result = diagnostic.healthy_summary([{"windows": windows} for windows in series], after_minute=True)
        self.assertEqual(5, result["windows"])
        self.assertEqual({"alarm": 4, "clear": 0, "unknown": 1, "episodes": 3, "episodes_per_hour": 216},
                         result["decisions"]["positive_account_pressure"])
