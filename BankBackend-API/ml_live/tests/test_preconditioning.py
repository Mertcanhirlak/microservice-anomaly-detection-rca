import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from experiments.protocol import REPO, atomic_json, build_plan
from ml_live import preconditioning as prep


class PreparationTests(unittest.TestCase):
    def test_fixed_plan_covers_full_path_both_directions_without_fault_or_retry(self):
        config = prep.config_for({"ordinal": 1, "seed": 348333455})
        rows = build_plan(config)
        prep.require_actions(rows)
        self.assertEqual(144, len(rows))
        self.assertIsNone(config["fault"])
        self.assertNotIn("nominal_quota_us", config)
        self.assertFalse(prep.POLICY["automatic_retry"])
        self.assertEqual(2, config["traffic"][0]["rps"])

    def test_preparation_rejects_warmup_504_and_generator_drop_even_if_base_quality_passes(self):
        with tempfile.TemporaryDirectory(dir=REPO.parent / "tmp") as directory:
            run = Path(directory)
            atomic_json(run / "manifest.json", {"planned_request_count": 4, "cleanup": {"passed": True}, "reconciliation": {"passed": True}})
            atomic_json(run / "seal.json", {"test": True})
            rows = [{"action": action, "sender_ordinal": sender, "outcome": "http", "http_status": 200, "offset_ns": -10**9}
                    for action, sender in (("transfer", 0), ("balance", 0), ("history", 0), ("transfer", 1))]
            def save():
                (run / "requests.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
            with patch.object(prep, "validate", return_value={"integrity_passed": True, "quality_passed": True, "status": "completed"}):
                save()
                self.assertTrue(prep.inspect(run)["passed"])
                rows[0]["http_status"] = 504
                save()
                self.assertFalse(prep.inspect(run)["passed"])
                rows[0].update(http_status=None, outcome="generator_drop")
                save()
                self.assertFalse(prep.inspect(run)["passed"])

    def test_failed_preparation_is_preserved_without_a_second_attempt(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory(dir=REPO.parent / "tmp") as directory:
            state = {"sessions": [], "status": "running"}
            runner = SimpleNamespace(run=Path(directory) / "run", run_session=lambda: (Path(directory) / "run", {}))
            with patch.object(prep, "Runner", return_value=runner) as constructor, patch.object(prep, "inspect", return_value={"passed": False}), patch.object(prep, "database_state", return_value=prep.EXPECTED_DB):
                with self.assertRaisesRegex(ValueError, "Fixed preparation failed"):
                    prep.execute(Path(directory), {"ordinal": 0}, state)
                constructor.assert_called_once()
                self.assertFalse(state["preconditioning"][0]["passed"])
                self.assertFalse(state["sessions"])
                self.assertNotIn("active_run", state)
