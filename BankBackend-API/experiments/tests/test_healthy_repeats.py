import json
import unittest
from collections import Counter, defaultdict
from pathlib import Path
from unittest.mock import patch

from experiments.healthy_repeats import config_for, create_study, design, execute_study
from experiments.protocol import build_plan, load_config
from experiments.tests.test_protocol import unit_directory


class HealthyRepeatTests(unittest.TestCase):
    def test_rates_roles_and_lifecycle_conditions_are_balanced(self):
        rows = design()
        counts = Counter((row["role"], row["rps"], row["condition"]) for row in rows)
        self.assertEqual(12, len(counts))
        self.assertEqual({1}, set(counts.values()))
        groups = defaultdict(set)
        for row in rows:
            groups[row["block"]].add(row["role"])
        self.assertTrue(all(len(roles) == 1 for roles in groups.values()))
        self.assertEqual(12, len({row["seed"] for row in rows}))

    def test_longer_warmup_covers_history_and_plans_match_preregistered_cost(self):
        total, measured = 0, 0
        with unit_directory() as directory:
            path = Path(directory) / "config.json"
            for row in design():
                config = config_for(row, "study")
                path.write_text(json.dumps(config))
                loaded = load_config(path)
                plan = build_plan(loaded)
                self.assertEqual(config, loaded)
                self.assertGreaterEqual(config["warmup_seconds"], 70)
                total += len(plan)
                measured += sum(item["offset_ns"] >= 0 for item in plan)
                config["warmup_seconds"] = 121
                path.write_text(json.dumps(config))
                with self.assertRaises(ValueError):
                    load_config(path)
        self.assertEqual(16200, total)
        self.assertEqual(10800, measured)

    def test_modified_preregistered_config_is_rejected_before_any_docker_work(self):
        with unit_directory() as directory, patch("experiments.healthy_repeats.REPO", Path(directory)):
            path = create_study()
            config_path = path / "session-01.json"
            config = json.loads(config_path.read_text())
            config["seed"] += 1
            config_path.write_text(json.dumps(config))
            with patch("experiments.healthy_repeats.command", side_effect=AssertionError("Docker must not be touched")):
                with self.assertRaisesRegex(ValueError, "preregistered"):
                    execute_study(path)


if __name__ == "__main__":
    unittest.main()
