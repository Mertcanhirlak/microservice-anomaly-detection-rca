import copy
from contextlib import contextmanager
from collections import Counter
import unittest
from unittest.mock import patch

from experiments import balanced_completion as completion
from experiments import collection_campaign as campaign
from experiments import campaign_processing as processing
from experiments.protocol import atomic_json, digest
from experiments.tests.test_collection_campaign import environment
from experiments.tests.test_protocol import unit_directory


@contextmanager
def parent_environment(fail_at=17):
    with unit_directory() as root, environment(root,fail_at=fail_at) as calls:
        with patch.object(processing,"LOCK",campaign.LOCK), patch.object(processing,"BATCH_LOCK",campaign.BATCH_LOCK):
            parent = campaign.create_campaign("balanced-healthy",1,123,recipe_version=3)
            with unittest.TestCase().assertRaisesRegex(ValueError,"Technical checks failed"):
                campaign.run_campaign(parent)
            yield parent,calls


class BalancedCompletionTests(unittest.TestCase):
    def test_only_missing_blocks_are_planned_with_original_workloads_and_roles(self):
        with parent_environment() as (parent,calls):
            before = {p.name:p.read_bytes() for p in parent.iterdir() if p.is_file()}
            path = completion.create_completion(parent)
            plan = campaign.verify_plan(path)
            self.assertEqual(17,calls["calls"])
            self.assertEqual(list(range(17,25)),[r["original_ordinal"] for r in plan["design"]])
            self.assertEqual(list(range(1,9)),[r["ordinal"] for r in plan["design"]])
            old = campaign.verify_plan(parent)
            self.assertEqual(Counter(r["role"] for r in old["design"][16:]),Counter(r["role"] for r in plan["design"]))
            self.assertEqual((8,4),(plan["expected"]["sessions"],plan["diversity"]["process_blocks"]))
            self.assertEqual({old["request_plan_sha256"][str(i)] for i in range(17,25)},set(plan["request_plan_sha256"].values()))
            self.assertEqual(before,{p.name:p.read_bytes() for p in parent.iterdir() if p.is_file()})
            self.assertFalse((path / "state.json").exists())

    def test_completion_pauses_on_a_full_block_and_resumes_without_repeating(self):
        with parent_environment() as (parent,calls):
            path = completion.create_completion(parent)
            state = campaign.run_campaign(path,max_sessions=1)
            self.assertEqual(("paused",2),(state["status"],state["completed_sessions"]))
            with self.assertRaisesRegex(ValueError,"Only completed campaigns"):
                completion.completed_selection(path)
            campaign.run_campaign(path)
            self.assertEqual(25,calls["calls"])
            entries,selected,bridge = completion.completed_selection(path)
            self.assertEqual(24,len(selected))
            self.assertEqual({"train_candidate":12,"validation":12},dict(Counter(r["role"] for r in selected)))
            self.assertEqual((24,12),(bridge["unique_workload_plans"],bridge["process_blocks"]))
            self.assertEqual("failed",campaign.read(parent / "state.json")["status"])
            self.assertEqual([17], [r["ordinal"] for r in entries[0]["technical_review"]["excluded_sessions"]])
            self.assertTrue(bridge["daily_cell_coverage_complete"])
            self.assertFalse(bridge["independent_second_day_claimed"])
            with self.assertRaisesRegex(ValueError,"Review one failed campaign"):
                processing.admit([parent,path],{17:"Not a general cross-cohort bypass"})

    def test_runtime_image_change_is_rejected_before_any_completion_traffic(self):
        with parent_environment() as (parent,calls):
            path = completion.create_completion(parent)
            original_stack = campaign.stack_snapshot.side_effect
            def changed():
                stack = original_stack()
                stack["bank-account"]["image_id"] = "different-image"
                return stack
            with patch.object(campaign,"stack_snapshot",side_effect=changed):
                with self.assertRaisesRegex(ValueError,"Completion runtime images differ"):
                    campaign.run_campaign(path)
            self.assertEqual(17,calls["calls"])

    def test_parent_metadata_change_invalidates_the_link(self):
        with parent_environment() as (parent,_):
            path = completion.create_completion(parent)
            state = campaign.read(parent / "state.json")
            state["error"] = "tampered"
            atomic_json(parent / "state.json",state)
            with self.assertRaisesRegex(ValueError,"Parent metadata checksum mismatch"):
                campaign.verify_plan(path)

    def test_failed_continuing_member_cannot_drop_its_accepted_fresh_member(self):
        with parent_environment(fail_at=2) as (parent,_):
            with self.assertRaisesRegex(ValueError,"first failed fresh capture"):
                completion.create_completion(parent)

    def test_source_compatibility_excludes_application_engine_protocol_and_feature_changes(self):
        before = {"experiments/archive.py":"a","ml_data/features.py":"f","Program.cs":"p"}
        source = lambda values: {"files_sha256":values,"fingerprint":digest(values)}
        after = {**before,"experiments/archive.py":"b"}
        report = completion.source_compatibility(source(before),source(after))
        self.assertEqual({"experiments/archive.py"},set(report["reviewed_file_changes"]))
        for name in ("Program.cs","ml_data/features.py","experiments/engine.py","experiments/protocol.py","requirements-ml.txt"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError,"Unreviewed source change"):
                completion.source_compatibility(source(before),source({**after,name:"changed"}))

    def test_completion_binding_and_runtime_are_not_editable(self):
        with parent_environment() as (parent,_):
            path = completion.create_completion(parent)
            original = campaign.read(path / "campaign.json")
            changed = copy.deepcopy(original)
            changed["completion_of"]["accepted_ordinals"] = []
            atomic_json(path / "campaign.json",changed)
            with self.assertRaisesRegex(ValueError,"Completion parent binding changed"):
                campaign.verify_plan(path)
            changed = copy.deepcopy(original)
            changed["runtime"] = {"different":True}
            atomic_json(path / "campaign.json",changed)
            with self.assertRaisesRegex(ValueError,"runtime differs"):
                campaign.verify_plan(path)

    def test_processing_uses_a_new_output_with_the_explicit_bridge(self):
        with parent_environment() as (parent,_):
            path = completion.create_completion(parent)
            campaign.run_campaign(path)
            with patch.object(processing,"_process_admitted",return_value={"passed":True}) as build:
                self.assertTrue(completion.process_completed_day(path)["passed"])
            args = build.call_args.args
            self.assertEqual(24,len(args[1]))
            self.assertTrue(str(args[3]).endswith("-completed-r1"))
            self.assertTrue(args[5]["parent_failed_status_retained"])


if __name__ == "__main__":
    unittest.main()
