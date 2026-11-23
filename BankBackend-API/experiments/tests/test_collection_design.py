import copy
import json
import statistics
import unittest
from pathlib import Path
from unittest.mock import patch

from experiments import collection_campaign as campaign
from experiments.campaign_processing import admit, describe, pair_effects
from experiments.collection_design import config_for, design, diversity_report
from experiments.protocol import atomic_json, build_plan, digest, load_config
from experiments.tests.test_collection_campaign import environment
from experiments.tests.test_protocol import unit_directory


class CollectionDesignTests(unittest.TestCase):
    def test_legacy_workload_bytes_remain_identical(self):
        row = {"ordinal": 1, "role": "development_only", "scenario": "healthy", "traffic_pattern": "variable", "seed": 464958425}
        config = campaign.config_for(row, "legacy", "pilot")
        self.assertEqual("12cecbc9eff6fb981de0ed454ccfe9e5edf898dcdbe81717f84107857e778f76", digest(build_plan(config)))

    def test_daily_recipe_has_balanced_roles_and_paired_controls_for_all_four_faults(self):
        rows = design("development", 1, 123)
        configs = [config_for(r, "daily", "development") for r in rows]
        report = diversity_report(rows, configs, [build_plan(c) for c in configs])
        self.assertEqual((16, 12, 4), (report["sessions"], report["unique_request_plans"], report["matched_pairs"]))
        self.assertEqual({"train_candidate": 4, "validation": 4, "development_only": 8}, report["roles"])
        self.assertEqual(3, len(report["mixes"]))
        self.assertEqual(4, len({r["scenario"] for r in rows if r["condition"] == "treatment"}))
        self.assertTrue(all(c["fault"] is None for c in configs if c["partition"] in {"train_candidate", "validation"}))
        self.assertTrue(all(c["partition"] != "test" for c in configs))

    def test_seed_changes_workloads_and_explicit_same_seed_reproduces_them(self):
        for profile in ("healthy-train", "healthy-validation", "development", "fault-development", "pilot"):
            a, b = design(profile, 1, 123), design(profile, 1, 456)
            self.assertEqual(a, design(profile, 1, 123))
            hashes_a = {digest(build_plan(config_for(r, "a", profile))) for r in a}
            hashes_b = {digest(build_plan(config_for(r, "b", profile))) for r in b}
            self.assertFalse(hashes_a & hashes_b)

    def test_same_master_seed_cannot_clone_workload_across_train_validation_profiles(self):
        hashes = [{digest(build_plan(config_for(r, "name", profile))) for r in design(profile, 2, 123)}
            for profile in ("healthy-train", "healthy-validation")]
        self.assertFalse(hashes[0] & hashes[1])

    def test_jitter_changes_arrival_gaps_without_reordering_or_changing_paired_actions(self):
        config = config_for(next(r for r in design("pilot", 1, 123) if r["traffic_pattern"] == "4"), "name", "pilot")
        rows = build_plan(config)
        gaps = [b["offset_ns"]-a["offset_ns"] for a, b in zip(rows, rows[1:])]
        self.assertTrue(all(gap > 0 for gap in gaps))
        self.assertGreater(statistics.pstdev(gaps), 1_000_000)
        regular = build_plan({**config, "arrival_process": "regular"})
        self.assertEqual(len(regular), len(rows))
        self.assertEqual([{k: v for k, v in r.items() if k != "offset_ns"} for r in regular],
                         [{k: v for k, v in r.items() if k != "offset_ns"} for r in rows])

    def test_all_profiles_and_max_repetitions_stay_within_runner_bounds(self):
        for profile in ("healthy-train", "healthy-validation", "development", "fault-development", "pilot"):
            for row in design(profile, 1 if profile == "pilot" else 5, 123):
                config = config_for(row, "bounds", profile)
                with unit_directory() as root:
                    file = Path(root) / "config.json"
                    atomic_json(file, config)
                    self.assertEqual(config, load_config(file))
                self.assertLessEqual(len(build_plan(config)), 10000)
                if config["fault"]:
                    self.assertGreaterEqual(config["duration_seconds"]-sum(config["fault"][k] for k in ("start_seconds", "duration_seconds")), 60)

    def test_corrupt_pair_and_unintended_workload_duplicates_are_rejected(self):
        rows = design("pilot", 1, 123)
        configs = [config_for(r, "name", "pilot") for r in rows]
        plans = [build_plan(c) for c in configs]
        changed = copy.deepcopy(plans)
        changed[0][0]["amount_cents"] += 1
        with self.assertRaisesRegex(ValueError, "identical request plan"):
            diversity_report(rows, configs, changed)
        with self.assertRaises(ValueError):
            diversity_report(rows+rows, configs+configs, plans+plans)

    def test_version2_pause_resume_and_admission_preserve_intentional_pairs(self):
        with unit_directory() as root, environment(root) as calls:
            path = campaign.create_campaign("pilot", 1, 123, recipe_version=2)
            self.assertEqual(2, campaign.verify_plan(path)["recipe_version"])
            campaign.run_campaign(path, max_sessions=1)
            campaign.run_campaign(path)
            self.assertEqual(4, calls["calls"])
            self.assertTrue(campaign.verify_campaign(path)["ready_for_review"])
            _, sessions, duplicates = admit([path])
            self.assertEqual((4, 2), (len(sessions), len(duplicates)))
            self.assertTrue(all(r["intentional_matched_pair"] for r in duplicates))

    def test_admission_rejects_repeated_run_and_incomplete_campaign(self):
        with unit_directory() as root, environment(root):
            path = campaign.create_campaign("pilot", 1, 123, recipe_version=2)
            campaign.run_campaign(path, max_sessions=1)
            with self.assertRaisesRegex(ValueError, "Only completed"):
                admit([path])
            campaign.run_campaign(path)
            with self.assertRaisesRegex(ValueError, "Duplicate run"):
                admit([path, path])

    def test_descriptive_summary_keeps_nulls_and_constant_normal_feature_visible(self):
        self.assertEqual({"observed": 2, "minimum": 0., "maximum": 0., "mean": 0., "stddev": 0., "constant": True}, describe([None, 0, 0]))
        self.assertIsNone(describe([None])["mean"])


if __name__ == "__main__":
    unittest.main()
