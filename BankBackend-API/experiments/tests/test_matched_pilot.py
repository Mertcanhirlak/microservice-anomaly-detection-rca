from contextlib import ExitStack, contextmanager
import copy
from pathlib import Path
import unittest
from unittest.mock import patch

from experiments import collection_campaign as legacy
from experiments import matched_pilot as pilot
from experiments.protocol import atomic_json, build_plan, digest, SERVICES
from experiments.tests.test_collection_campaign import environment
from experiments.tests.test_protocol import unit_directory


@contextmanager
def pilot_environment(root, **options):
    with environment(root, **options) as calls, ExitStack() as stack:
        root = Path(root)
        for name in ("STUDIES", "RUNS", "CONTROL", "LOCK", "BATCH_LOCK"):
            stack.enter_context(patch.object(pilot, name, getattr(legacy, name)))
        for name in ("Runner", "source_snapshot", "stack_snapshot", "command", "validate", "host_context", "database_state", "ensure_ready"):
            stack.enter_context(patch.object(pilot, name, getattr(legacy, name)))
        prior = root / "prior-inputs"
        source = legacy.source_snapshot(root / "prior.zip")
        atomic_json(prior / "source-bindings.json", {"offline_source": source})
        stack.enter_context(patch.object(pilot.shared, "DEFAULT_INPUTS", prior))
        binding = {"images": {s: s for s in SERVICES}, "frozen_at_utc": "2000-01-01T00:00:00+00:00",
            "training_processes": [], "training_capture_intervals": []}
        stack.enter_context(patch.object(pilot, "model_binding", return_value=binding))
        yield calls


class MatchedPilotTests(unittest.TestCase):
    def test_three_cases_are_paired_identically_with_six_fresh_development_lifecycles(self):
        spec = pilot.read(pilot.SPEC)
        rows = pilot.design(spec, 123)
        self.assertEqual(rows, pilot.design(spec, 123))
        self.assertNotEqual(rows, pilot.design(spec, 456))
        self.assertEqual(6, len(rows))
        unique = set()
        measured = total = 0
        for i in range(0, 6, 2):
            pair = rows[i:i+2]
            self.assertEqual({"control", "treatment"}, {r["condition"] for r in pair})
            configs = [pilot.config_for(spec, r, "name") for r in pair]
            self.assertEqual(1, len({digest(build_plan(c)) for c in configs}))
            unique.add(digest(build_plan(configs[0])))
            self.assertEqual(1, sum(c["fault"] is not None for c in configs))
            self.assertTrue(all(c["partition"] == "development_only" and c["lifecycle_condition"] == "fresh" for c in configs))
            self.assertNotEqual(configs[0]["lifecycle_group"], configs[1]["lifecycle_group"])
            for config in configs:
                requests = build_plan(config)
                measured += sum(r["offset_ns"] >= 0 for r in requests)
                total += len(requests)
        self.assertEqual((3, 5760, 10080), (len(unique), measured, total))

    def test_timing_and_fault_treatment_contract_cannot_be_silently_changed(self):
        spec = pilot.read(pilot.SPEC)
        for change in (lambda s: s.update(partition="test"), lambda s: s.update(measurement_seconds=300),
                       lambda s: s["cases"][0]["fault"].update(delay_ms=700)):
            bad = copy.deepcopy(spec)
            change(bad)
            with self.assertRaises(ValueError):
                pilot.validate_spec(bad)

    def test_planning_starts_no_traffic_and_config_tampering_is_rejected(self):
        with unit_directory() as root, pilot_environment(root) as calls:
            path = pilot.create(123)
            self.assertEqual(0, calls["calls"])
            self.assertEqual(6, len(pilot.verify_plan(path)["design"]))
            config = pilot.read(path / "session-001.json")
            config["seed"] += 1
            atomic_json(path / "session-001.json", config)
            with self.assertRaisesRegex(ValueError, "checksum"):
                pilot.run(path)
            self.assertEqual(0, calls["restart"])

    def test_pause_finishes_pair_and_resume_never_repeats_accepted_captures(self):
        with unit_directory() as root, pilot_environment(root) as calls:
            path = pilot.create(123)
            self.assertEqual("paused", pilot.run(path, max_sessions=1)["status"])
            self.assertEqual((2, 2), (calls["calls"], calls["restart"]))
            self.assertFalse(pilot.verify_collection(path)["ready_for_processing"])
            self.assertEqual("completed", pilot.run(path)["status"])
            self.assertEqual((6, 6), (calls["calls"], calls["restart"]))
            self.assertTrue(pilot.verify_collection(path)["ready_for_processing"])
            self.assertFalse(pilot.BATCH_LOCK.exists())
            with self.assertRaisesRegex(ValueError, "Only a clean paused"):
                pilot.run(path)

    def test_operator_stop_waits_for_the_current_complete_pair(self):
        with unit_directory() as root, pilot_environment(root, stop_at=1) as calls:
            path = pilot.create(123)
            result = pilot.run(path)
            self.assertEqual(("paused", 2, "operator_stop"), (result["status"], calls["calls"], result["pause_reason"]))

    def test_source_change_stops_before_any_restart_or_traffic(self):
        with unit_directory() as root, pilot_environment(root, source_changed=True) as calls:
            path = pilot.create(123)
            with self.assertRaisesRegex(ValueError, "Source changed"):
                pilot.run(path)
            self.assertEqual((0, 0), (calls["calls"], calls["restart"]))
            self.assertFalse(pilot.BATCH_LOCK.exists())

    def test_technical_failure_is_preserved_and_cannot_be_resumed(self):
        with unit_directory() as root, pilot_environment(root, fail_at=1) as calls:
            path = pilot.create(123)
            with self.assertRaisesRegex(ValueError, "Technical checks failed"):
                pilot.run(path)
            self.assertEqual((1, "failed"), (calls["calls"], pilot.status(path)["status"]))
            with self.assertRaisesRegex(ValueError, "Only a clean paused"):
                pilot.run(path)

    def test_capture_metadata_tamper_is_not_accepted(self):
        with unit_directory() as root, pilot_environment(root):
            path = pilot.create(123)
            pilot.run(path, max_sessions=1)
            state = pilot.read(path / "collection.json")
            (Path(state["sessions"][0]["run_path"]) / "manifest.json").write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "binding changed"):
                pilot.verify_collection(path)


if __name__ == "__main__":
    unittest.main()
