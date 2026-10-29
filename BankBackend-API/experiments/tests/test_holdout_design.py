import unittest
from collections import Counter
from experiments.healthy_holdout import reserved_design
from experiments.healthy_repeats import config_for
from experiments.protocol import build_plan


class HoldoutDesignTests(unittest.TestCase):
    def test_reserved_design_covers_each_rate_and_condition_without_training(self):
        reservation = {"rates_by_lifecycle": [[1, 4], [4, 10], [10, 1]], "seeds": list(range(2026102900, 2026102906)), "condition_order": ["fresh", "reused"]}
        rows = reserved_design(reservation)
        self.assertEqual(6, len(rows))
        self.assertEqual({"test"}, {row["role"] for row in rows})
        self.assertEqual(6, len(Counter((row["rps"], row["condition"]) for row in rows)))
        plans = [build_plan(config_for(row, "holdout")) for row in rows]
        self.assertEqual(8100, sum(len(plan) for plan in plans))
        self.assertEqual(5400, sum(item["offset_ns"] >= 0 for plan in plans for item in plan))
        reservation["seeds"][1] = reservation["seeds"][0]
        with self.assertRaises(ValueError):
            reserved_design(reservation)
