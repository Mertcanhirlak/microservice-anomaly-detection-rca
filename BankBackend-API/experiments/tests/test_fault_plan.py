import copy
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from experiments.fault_plan import (DEFAULT_SPEC, config_for, create_plan, file_hash,
                                    plan_summary, read, validate_spec, verify_plan)
from experiments.protocol import atomic_json, build_plan, digest
from experiments.tests.test_protocol import unit_directory


class FaultPlanningTests(unittest.TestCase):
    def setUp(self):
        self.spec = read(DEFAULT_SPEC)
        self.frozen = {"binding": {"bundle_path": "unused-frozen-bundle"}, "application_images": {"bank-account": "fixed-image"}}

    def create(self, directory):
        with patch("experiments.fault_plan.frozen_context", return_value=self.frozen):
            return create_plan(DEFAULT_SPEC, "unused-frozen-bundle", Path(directory) / "new-study")

    def test_workload_is_paired_across_fault_types_and_budget_is_exact(self):
        summary = plan_summary(self.spec)
        self.assertEqual((7200, 9900, 1980, 144, 1440), tuple(summary[name] for name in (
            "measured_requests_expected", "all_requests_with_warmup_expected", "traffic_seconds",
            "system_windows_expected_per_method", "prediction_rows_expected")))
        self.assertEqual((36, 36, 72), tuple(summary[name] for name in (
            "pre_injection_windows_expected_per_method", "injection_overlap_windows_expected_per_method",
            "recovery_unknown_windows_expected_per_method")))
        for rate in (1, 4, 10):
            rows = [row for row in self.spec["sessions"] if row["rps"] == rate]
            self.assertEqual(build_plan(config_for(self.spec, rows[0], "study")), build_plan(config_for(self.spec, rows[1], "study")))

    def test_every_session_is_test_only_and_has_its_own_fresh_lifecycle(self):
        configs = [config_for(self.spec, row, "study") for row in self.spec["sessions"]]
        self.assertEqual(6, len({config["lifecycle_group"] for config in configs}))
        for config in configs:
            self.assertEqual("test", config["partition"])
            self.assertEqual("fresh", config["lifecycle_condition"])
            self.assertEqual(240, config["duration_seconds"])
            self.assertGreaterEqual(config["warmup_seconds"], 70)
            self.assertEqual(60, config["fault"]["start_seconds"])
            self.assertEqual(60, config["fault"]["duration_seconds"])

    def test_rejects_role_leakage_policy_tuning_duplicate_cells_and_unpaired_workloads(self):
        changes = [lambda x: x.update(partition="train_candidate"),
                   lambda x: x["evaluation_policy"].update(threshold_changes=True),
                   lambda x: x["evaluation_policy"].update(performance_pass_threshold=.9),
                   lambda x: x["collection_policy"].update(automatic_retry=True),
                   lambda x: x["timing"].update(warmup_seconds=10),
                   lambda x: x["sessions"][0].update(rps=4),
                   lambda x: x["sessions"][0].update(seed=123)]
        for change in changes:
            spec = copy.deepcopy(self.spec)
            change(spec)
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                validate_spec(spec)

    def test_creation_and_verification_never_start_traffic_and_preserve_source_bytes(self):
        with unit_directory() as directory, patch("experiments.engine.Runner.run_session") as run:
            output = self.create(directory)
            self.assertEqual(DEFAULT_SPEC.read_bytes(), (output / "design-spec.json").read_bytes())
            with patch("experiments.fault_plan.frozen_context", return_value=self.frozen):
                proof = verify_plan(output)
            self.assertTrue(proof["passed"])
            self.assertFalse(proof["traffic_started"])
            self.assertFalse(proof["collector_implemented"])
            run.assert_not_called()
            with self.assertRaises(FileExistsError):
                self.create(directory)

    def test_edited_config_is_rejected_even_if_its_checksums_are_recomputed(self):
        with unit_directory() as directory:
            output = self.create(directory)
            record = read(output / "study.json")
            row = record["design"][0]
            config = read(row["config_path"])
            config["partition"] = "train_candidate"
            atomic_json(Path(row["config_path"]), config)
            row.update(config_sha256=file_hash(row["config_path"]), plan_sha256=digest(build_plan(config)))
            record["design_sha256"] = digest(record["design"])
            atomic_json(output / "study.json", record)
            with self.assertRaisesRegex(ValueError, "role, lifecycle or treatment"):
                verify_plan(output)

    def test_missing_session_is_rejected_even_if_design_checksum_is_recomputed(self):
        with unit_directory() as directory:
            output = self.create(directory)
            record = read(output / "study.json")
            record["design"].pop()
            record["design_sha256"] = digest(record["design"])
            atomic_json(output / "study.json", record)
            with self.assertRaisesRegex(ValueError, "inventory"):
                verify_plan(output)

    def test_corrupt_source_archive_and_changed_frozen_model_are_rejected(self):
        with unit_directory() as directory:
            output = self.create(directory)
            with patch("experiments.fault_plan.frozen_context", return_value={"changed": True}):
                with self.assertRaisesRegex(ValueError, "Frozen model"):
                    verify_plan(output)
            with (output / "planning-sources.zip").open("ab") as file:
                file.write(b"corruption")
            with self.assertRaisesRegex(ValueError, "source ZIP changed"):
                verify_plan(output)

    def test_active_measurement_lock_prevents_plan_creation(self):
        with unit_directory() as directory:
            lock = Path(directory) / "experiment.lock"
            lock.write_text("active")
            with patch("experiments.fault_plan.LOCK", lock), self.assertRaisesRegex(ValueError, "owns the environment"):
                create_plan(DEFAULT_SPEC, "unused-frozen-bundle", Path(directory) / "refused")
            self.assertFalse((Path(directory) / "refused").exists())


if __name__ == "__main__":
    unittest.main()
