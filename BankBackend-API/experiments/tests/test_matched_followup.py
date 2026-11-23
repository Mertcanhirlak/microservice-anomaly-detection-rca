from pathlib import Path
import unittest
from unittest.mock import patch

from experiments import matched_pilot as pilot
from experiments.protocol import build_plan, digest
from experiments.tests.test_matched_pilot import pilot_environment
from experiments.tests.test_protocol import unit_directory


class MatchedFollowupTests(unittest.TestCase):
    def test_account_then_two_independent_transfer_pairs(self):
        spec = pilot.read(pilot.FOLLOWUP_SPEC)
        rows = pilot.design(spec, 123)
        self.assertEqual(["account-delay-250"] * 2 + ["transfer-error"] * 4, [r["case"]["scenario"] for r in rows])
        self.assertEqual([r["condition"] for r in rows[2:4]], [r["condition"] for r in reversed(rows[4:6])])
        hashes = [digest(build_plan(pilot.config_for(spec, row, "followup"))) for row in rows]
        self.assertEqual(hashes[::2], hashes[1::2])
        self.assertEqual(3, len(set(hashes)))
        _, config = pilot.archive_check(spec, 123, "followup")
        requests = build_plan(config)
        self.assertEqual(1506, len(requests))
        self.assertEqual(6, sum(r["offset_ns"] < -90_000_000_000 for r in requests))
        self.assertEqual(600, sum(r["offset_ns"] >= 0 for r in requests))
        self.assertIsNone(config["fault"])
        self.assertNotIn("comparison_group", config)

    def test_archive_check_boundary_preserves_result_and_resumes_six_sessions(self):
        with unit_directory() as root, pilot_environment(root) as calls, patch.object(pilot, "isolate_spool", side_effect=lambda path, ordinal: str(pilot.retention_path(path, ordinal))):
            path = pilot.create(123, followup=True)
            paused = pilot.run(path, check_only=True)
            self.assertEqual(("paused", 0, True), (paused["status"], paused["accepted_sessions"], paused["archive_check_passed"]))
            self.assertEqual(1, calls["calls"])
            self.assertFalse(pilot.verify_collection(path)["ready_for_processing"])
            self.assertEqual("completed", pilot.run(path)["status"])
            self.assertEqual(7, calls["calls"])
            self.assertTrue(pilot.verify_collection(path)["ready_for_processing"])

    def test_archive_check_failure_prevents_first_pair(self):
        with unit_directory() as root, pilot_environment(root, fail_at=0) as calls, patch.object(pilot, "isolate_spool", side_effect=lambda path, ordinal: str(pilot.retention_path(path, ordinal))):
            path = pilot.create(123, followup=True)
            with self.assertRaisesRegex(ValueError, "Technical checks failed"):
                pilot.run(path)
            status = pilot.status(path)
            self.assertEqual(("failed", 0, False), (status["status"], status["accepted_sessions"], status["archive_check_passed"]))
            self.assertEqual(1, calls["calls"])
            self.assertFalse(pilot.BATCH_LOCK.exists())

    def test_spool_moves_only_after_collector_stop_and_preserves_original_bytes(self):
        with unit_directory() as root:
            archive = Path(root) / "archive"
            traces = archive / "traces"
            traces.mkdir(parents=True)
            (traces / "bank-transfer.jsonl").write_bytes(b"broken record\n")
            with patch.object(pilot, "ARCHIVE", archive), patch.object(pilot, "command", side_effect=["", "", ""]) as docker:
                retained = Path(pilot.isolate_spool(Path(root) / "study", 0))
                self.assertEqual(["stop", "ps", "start"], [call.args[4] for call in docker.call_args_list])
            self.assertEqual(b"broken record\n", (retained / "traces/bank-transfer.jsonl").read_bytes())
            self.assertFalse(traces.exists())

    def test_spool_remains_in_place_if_writer_is_still_running(self):
        with unit_directory() as root:
            archive = Path(root) / "archive"
            traces = archive / "traces"
            traces.mkdir(parents=True)
            with patch.object(pilot, "ARCHIVE", archive), patch.object(pilot, "command", side_effect=["", "collector-id", ""]) as docker:
                with self.assertRaisesRegex(ValueError, "Collector still owns"):
                    pilot.isolate_spool(Path(root) / "study", 0)
                self.assertEqual("start", docker.call_args.args[4])
            self.assertTrue(traces.is_dir())


if __name__ == "__main__":
    unittest.main()
