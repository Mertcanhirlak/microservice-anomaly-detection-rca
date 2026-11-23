import copy
import unittest
from collections import Counter
from unittest.mock import patch

from experiments import collection_campaign as campaign
from experiments import campaign_processing as processing
from experiments.balanced_design import design, config_for, diversity_report
from experiments.collection_design import MIXES, PATTERNS
from experiments.protocol import build_plan, digest
from experiments.tests.test_collection_campaign import environment
from experiments.tests.test_protocol import unit_directory


class BalancedDesignTests(unittest.TestCase):
    def test_daily_factorial_has_every_cell_in_both_roles_and_balanced_process_conditions(self):
        rows = design("balanced-healthy", 1, 123, 1)
        self.assertEqual(24, len(rows))
        self.assertEqual({"train_candidate": 12, "validation": 12}, dict(Counter(r["role"] for r in rows)))
        for role in ("train_candidate", "validation"):
            selected = [r for r in rows if r["role"] == role]
            self.assertEqual({(p, m) for p in PATTERNS for m in MIXES}, {(r["traffic_pattern"], r["mix_name"]) for r in selected})
            self.assertEqual({"fresh": 6, "continuing": 6}, dict(Counter(r["condition"] for r in selected)))
        configs = [config_for(r, "one", "balanced-healthy") for r in rows]
        report = diversity_report(rows, configs, [build_plan(c) for c in configs])
        self.assertEqual((24, 12), (report["unique_request_plans"], report["process_blocks"]))
        self.assertTrue(all(c["fault"] is None for c in configs))

    def test_next_day_reverses_every_cell_condition_and_uses_new_plans(self):
        a, b = design("balanced-healthy", 1, 123, 1), design("balanced-healthy", 1, 123, 2)
        key = lambda r: (r["design_role"], r["traffic_pattern"], r["mix_name"])
        by_key = {key(r): r for r in b}
        self.assertTrue(all(r["condition"] != by_key[key(r)]["condition"] for r in a))
        hashes = lambda rows: {digest(build_plan(config_for(r, "same", "balanced-healthy"))) for r in rows}
        self.assertFalse(hashes(a) & hashes(b))
        self.assertEqual(a, design("balanced-healthy", 1, 123, 1))

    def test_blocks_are_consecutive_role_isolated_and_never_reuse_workload(self):
        rows = design("balanced-healthy", 1, 789, 1)
        for index in range(0, len(rows), 2):
            first, second = rows[index:index+2]
            self.assertEqual(("fresh", "continuing"), (first["condition"], second["condition"]))
            self.assertEqual(first["lifecycle_block"], second["lifecycle_block"])
            self.assertEqual(first["role"], second["role"])
            self.assertNotEqual(first["seed"], second["seed"])
        configs = [config_for(r, "one", "balanced-healthy") for r in rows]
        plans = [build_plan(c) for c in configs]
        plans[-1] = plans[0]
        with self.assertRaisesRegex(ValueError, "distinct"):
            diversity_report(rows, configs, plans)

    def test_pilot_is_four_development_captures_not_training_and_inputs_are_bounded(self):
        rows = design("balanced-pilot", 1, 123)
        self.assertEqual(4, len(rows))
        self.assertEqual({"development_only"}, {r["role"] for r in rows})
        self.assertEqual({"train_candidate", "validation"}, {r["design_role"] for r in rows})
        for r in rows:
            self.assertLessEqual(len(build_plan(config_for(r, "name", "balanced-pilot"))), 10000)
        for args in (("balanced-healthy", 0, 123, 1), ("balanced-pilot", 2, 123, 1), ("balanced-healthy", 1, 123, 0)):
            with self.assertRaises(ValueError):
                design(*args)


class BalancedRuntimeTests(unittest.TestCase):
    def test_pause_limit_finishes_both_captures_and_resume_uses_new_role_process(self):
        with unit_directory() as root, environment(root) as calls:
            path = campaign.create_campaign("balanced-pilot", 1, 123, recipe_version=3)
            state = campaign.run_campaign(path, max_sessions=1)
            self.assertEqual(("paused", 2, 1), (state["status"], calls["calls"], calls["restart"]))
            self.assertTrue(campaign.verify_campaign(path)["integrity_passed"])
            campaign.run_campaign(path)
            self.assertEqual((4, 2), (calls["calls"], calls["restart"]))
            self.assertTrue(campaign.verify_campaign(path)["ready_for_review"])
            with patch.object(processing, "LOCK", campaign.LOCK), patch.object(processing, "BATCH_LOCK", campaign.BATCH_LOCK):
                _, sessions, duplicates = processing.admit([path])
            self.assertEqual((4, []), (len(sessions), duplicates))

    def test_stop_after_first_capture_waits_until_its_process_block_is_complete(self):
        with unit_directory() as root, environment(root, stop_at=1) as calls:
            path = campaign.create_campaign("balanced-pilot", 1, 123, recipe_version=3)
            result = campaign.run_campaign(path)
            self.assertEqual(("paused", "operator_stop", 2), (result["status"], result["pause_reason"], calls["calls"]))

    def test_time_budget_reserves_the_whole_process_block_before_starting(self):
        with unit_directory() as root, environment(root) as calls:
            path = campaign.create_campaign("balanced-pilot", 1, 123, recipe_version=3)
            result = campaign.run_campaign(path, max_minutes=5)
            self.assertEqual(("paused", 0), (result["status"], calls["calls"]))

    def test_restart_between_captures_fails_before_new_workload(self):
        with unit_directory() as root, environment(root) as calls:
            path = campaign.create_campaign("balanced-pilot", 1, 123, recipe_version=3)
            original_stack = campaign.stack_snapshot.side_effect
            def changed_stack():
                stack = original_stack()
                if calls["calls"]:
                    stack["bank-account"]["started_at"] = "unexpected restart"
                return stack
            with patch.object(campaign, "stack_snapshot", side_effect=changed_stack):
                with self.assertRaisesRegex(ValueError, "changed before the continuing"):
                    campaign.run_campaign(path)
            self.assertEqual(1, calls["calls"])
            self.assertEqual("failed", campaign.read(path / "state.json")["status"])

    def test_plan_day_and_coverage_are_sealed(self):
        with unit_directory() as root, environment(root):
            path = campaign.create_campaign("balanced-healthy", 1, 123, recipe_version=3, collection_day=2)
            plan = campaign.verify_plan(path)
            self.assertEqual((3, 2, 24), (plan["recipe_version"], plan["collection_day"], len(plan["design"])))
            file = path / "campaign.json"
            changed = campaign.read(file)
            changed["collection_day"] = 1
            from experiments.protocol import atomic_json
            atomic_json(file, changed)
            with self.assertRaises(ValueError):
                campaign.verify_plan(path)

    def test_explicit_failed_prefix_review_keeps_complete_blocks_without_rewriting(self):
        with unit_directory() as root, environment(root, fail_at=3):
            path = campaign.create_campaign("balanced-pilot", 1, 123, recipe_version=3)
            with self.assertRaisesRegex(ValueError, "Technical checks failed"):
                campaign.run_campaign(path)
            before = {p.name: p.read_bytes() for p in path.iterdir() if p.is_file()}
            with patch.object(processing, "LOCK", campaign.LOCK), patch.object(processing, "BATCH_LOCK", campaign.BATCH_LOCK):
                with self.assertRaisesRegex(ValueError, "explicit technical review"):
                    processing.admit([path])
                entries, sessions, _ = processing.admit([path], {3: "Sealed quality failure; fourth capture never started"})
                with self.assertRaisesRegex(ValueError, "exactly the technically failed"):
                    processing.admit([path], {2: "Cannot discard a passed capture", 3: "Failure"})
            self.assertEqual([1, 2], [r["ordinal"] for r in sessions])
            self.assertEqual([4], entries[0]["technical_review"]["unattempted_ordinals"])
            self.assertTrue(entries[0]["technical_review"]["incomplete_daily_design"])
            self.assertEqual(before, {p.name: p.read_bytes() for p in path.iterdir() if p.is_file()})

    def test_prefix_review_cannot_keep_an_orphan_fresh_capture(self):
        with unit_directory() as root, environment(root, fail_at=2):
            path = campaign.create_campaign("balanced-pilot", 1, 123, recipe_version=3)
            with self.assertRaisesRegex(ValueError, "Technical checks failed"):
                campaign.run_campaign(path)
            with patch.object(processing, "LOCK", campaign.LOCK), patch.object(processing, "BATCH_LOCK", campaign.BATCH_LOCK):
                with self.assertRaisesRegex(ValueError, "Incomplete or cross-role balanced process block"):
                    processing.admit([path], {2: "Continuing capture failed"})


if __name__ == "__main__":
    unittest.main()
