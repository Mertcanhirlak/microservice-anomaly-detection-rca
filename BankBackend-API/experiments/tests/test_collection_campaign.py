import copy
import hashlib
import json
import os
import unittest
import zipfile
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from experiments import collection_campaign as campaign
from experiments.protocol import SERVICES, atomic_json, build_plan, digest
from experiments.tests.test_protocol import unit_directory


@contextmanager
def environment(root, fail_at=None, source_changed=False, stop_at=None):
    root = Path(root)
    studies, runs, control = (root / name for name in ("studies", "runs", "control"))
    state = {"restart": 0, "calls": 0}
    source_bytes = b"original implementation"
    hashes = {"code.py": hashlib.sha256(source_bytes).hexdigest()}
    source = {"fingerprint": digest(hashes), "files_sha256": hashes}

    def snapshot(destination):
        with zipfile.ZipFile(destination, "w") as archive:
            archive.writestr("code.py", source_bytes)
        if source_changed and destination.name == "current-source-check.zip":
            return {**source, "fingerprint": "changed"}
        return copy.deepcopy(source)

    def stack():
        return {name: {"image_id": name, "image_tag": name, "started_at": str(state["restart"]), "status": "running"}
            for name in SERVICES}

    def command(*args):
        if "restart" in args:
            state["restart"] += 1
        return ""

    def stamp(ns):
        return datetime.fromtimestamp(ns/1e9, timezone.utc).isoformat()

    class FakeRunner:
        def __init__(self, config_path):
            self.config = campaign.read(config_path)
            self.plan = build_plan(self.config)
            self.ordinal = int(config_path.stem.split("-")[-1])
            self.run = runs / config_path.parent.name / str(self.ordinal)

        def run_session(self):
            state["calls"] += 1
            self.run.mkdir(parents=True)
            measurement = 1_700_000_000_000_000_000+state["calls"]*1_000_000_000_000
            doc = {"config": self.config, "run_id": self.config["lifecycle_group"]+f":capture-{self.ordinal}", "status": "completed", "source": copy.deepcopy(source),
                "measurement_start_unix_ns": measurement, "stack_before": stack(),
                "capture_start_unix_ns": measurement-90_000_000_000, "capture_end_unix_ns": measurement+150_000_000_000,
                "fault_lease_id": "lease"}
            fault = self.config["fault"]
            if fault:
                doc["fault_start_unix_ns"] = measurement+fault["start_seconds"]*1_000_000_000
                doc["fault_end_unix_ns"] = doc["fault_start_unix_ns"]+fault["duration_seconds"]*1_000_000_000
            rows, hits = [], []
            for item in self.plan:
                start = measurement+item["offset_ns"]+1_000_000
                applied = bool(fault) and doc["fault_start_unix_ns"] <= start < doc["fault_end_unix_ns"]
                applied = applied and (fault["kind"] == "delay" or item["action"] == "transfer")
                code = 503 if applied and fault["kind"] == "error" else 200
                rows.append({**item, "scheduled_unix_ns": measurement+item["offset_ns"], "started_unix_ns": start,
                    "finished_unix_ns": start+10_000_000, "latency_ns": 10_000_000, "http_status": code, "outcome": "http"})
                if applied:
                    hits.append(start)
            if fault:
                atomic_json(self.run / "labels/fault-receipt.json", {"leaseId": "lease", "service": fault["target"],
                    "hitCount": len(hits), "firstAppliedAtUtc": stamp(min(hits)), "lastAppliedAtUtc": stamp(max(hits)),
                    "recordedAtUtc": stamp(doc["fault_end_unix_ns"]+1_000_000_000)})
            atomic_json(self.run / "manifest.json", doc)
            atomic_json(self.run / "seal.json", {})
            (self.run / "requests.jsonl").write_text("".join(json.dumps(r)+"\n" for r in rows), encoding="utf-8")
            if stop_at == self.ordinal:
                atomic_json(config_path_parent(self.config) / "stop-request.json", {"requested": True})
            return self.run, {"measured_requests": sum(r["offset_ns"] >= 0 for r in rows),
                "http_status_counts": {"200": len(rows)}, "generator_drops": 0}

    def config_path_parent(config):
        return studies / config["lifecycle_group"].split(":")[0]

    def validate(run):
        return {"integrity_passed": True, "quality_passed": int(run.name) != fail_at,
            "status": "completed", "errors": []}

    with ExitStack() as patches:
        for name, value in {"STUDIES": studies, "RUNS": runs, "CONTROL": control,
                "LOCK": control / "experiment.lock", "BATCH_LOCK": control / "fault-study.lock"}.items():
            patches.enter_context(patch.object(campaign, name, value))
        for name, function in {"source_snapshot": snapshot, "stack_snapshot": stack, "command": command,
                "validate": validate, "host_context": lambda: {"stack": stack(), "host": {}},
                "database_state": lambda: copy.deepcopy(campaign.EXPECTED_DB), "runtime": lambda: {},
                "storage_snapshot": lambda _: {"free_bytes": 100*campaign.GIB, "tracked_bytes": 0},
                "ensure_ready": lambda: None}.items():
            patches.enter_context(patch.object(campaign, name, side_effect=function))
        patches.enter_context(patch.object(campaign, "Runner", FakeRunner))
        patches.enter_context(patch("builtins.print"))
        yield state


class CollectionCampaignTests(unittest.TestCase):
    def test_profiles_keep_faults_out_of_training_and_final_test_out_of_all_packages(self):
        for profile in campaign.PROFILES:
            rows = campaign.design(profile, 1 if profile == "pilot" else 2, 123)
            for row in rows:
                config = campaign.config_for(row, "name", profile)
                self.assertNotEqual("test", config["partition"])
                if config["partition"] in {"train_candidate", "validation"}:
                    self.assertIsNone(config["fault"])
                self.assertEqual("fresh", config["lifecycle_condition"])
                self.assertLess(len(build_plan(config)), 10000)
        self.assertEqual(32, len(campaign.design("fault-development", 2, 123)))

    def test_design_is_deterministic_and_balanced_by_repeat_and_traffic(self):
        rows = campaign.design("fault-development", 2, 1)
        self.assertEqual(rows, campaign.design("fault-development", 2, 1))
        self.assertNotEqual(rows, campaign.design("fault-development", 2, 2))
        self.assertEqual(16, len({(r["scenario"], r["traffic_pattern"]) for r in rows if r["repetition"] == 1}))

    def test_plan_has_no_traffic_and_modified_config_is_rejected(self):
        with unit_directory() as root, environment(root) as calls:
            path = campaign.create_campaign("pilot", 1, 123)
            self.assertEqual(0, calls["calls"])
            self.assertEqual(1560, campaign.verify_plan(path)["expected"]["measured_requests"])
            file = path / "session-001.json"
            config = campaign.read(file)
            config["seed"] += 1
            atomic_json(file, config)
            with self.assertRaisesRegex(ValueError, "checksum"):
                campaign.verify_plan(path)

    def test_pause_and_resume_keeps_plan_and_never_repeats_completed_sessions(self):
        with unit_directory() as root, environment(root) as calls:
            path = campaign.create_campaign("pilot", 1, 123)
            original = (path / "campaign.json").read_bytes()
            first = campaign.run_campaign(path, max_sessions=1)
            self.assertEqual(("paused", 1), (first["status"], calls["calls"]))
            self.assertFalse(campaign.verify_campaign(path)["ready_for_review"])
            self.assertFalse(campaign.BATCH_LOCK.exists())
            result = campaign.run_campaign(path)
            self.assertEqual(("completed", 3), (result["status"], calls["calls"]))
            self.assertTrue(campaign.verify_campaign(path)["ready_for_review"])
            self.assertEqual(original, (path / "campaign.json").read_bytes())
            with self.assertRaisesRegex(ValueError, "Only a clean paused"):
                campaign.run_campaign(path)

    def test_stop_request_finishes_current_session_then_pauses(self):
        with unit_directory() as root, environment(root, stop_at=1) as calls:
            path = campaign.create_campaign("pilot", 1, 123)
            result = campaign.run_campaign(path)
            self.assertEqual(("paused", "operator_stop", 1), (result["status"], result["pause_reason"], calls["calls"]))
            self.assertTrue(campaign.verify_campaign(path)["integrity_passed"])

    def test_first_technical_failure_stops_and_cannot_resume(self):
        with unit_directory() as root, environment(root, fail_at=1) as calls:
            path = campaign.create_campaign("pilot", 1, 123)
            with self.assertRaisesRegex(ValueError, "Technical checks failed"):
                campaign.run_campaign(path)
            self.assertEqual(1, calls["calls"])
            self.assertEqual("failed", campaign.read(path / "state.json")["status"])
            self.assertFalse(campaign.verify_campaign(path)["ready_for_review"])
            with self.assertRaisesRegex(ValueError, "Only a clean paused"):
                campaign.run_campaign(path)

    def test_source_change_prevents_restart_and_traffic(self):
        with unit_directory() as root, environment(root, source_changed=True) as calls:
            path = campaign.create_campaign("pilot", 1, 123)
            with self.assertRaisesRegex(ValueError, "Source changed"):
                campaign.run_campaign(path)
            self.assertEqual((0, 0), (calls["calls"], calls["restart"]))
            self.assertFalse(campaign.BATCH_LOCK.exists())

    def test_disk_and_time_limits_pause_before_dispatch(self):
        with unit_directory() as root, environment(root) as calls:
            path = campaign.create_campaign("pilot", 1, 123)
            result = campaign.run_campaign(path, max_minutes=5)
            self.assertEqual(("paused", "time_budget_boundary", 0), (result["status"], result["pause_reason"], calls["calls"]))
            plan, state = campaign.verify_plan(path), campaign.read(path / "state.json")
            storage = {"free_bytes": 9*campaign.GIB, "tracked_bytes": 0}
            self.assertEqual("minimum_free_disk_headroom", campaign.budget_reason(plan, state, storage))
            storage = {"free_bytes": 100*campaign.GIB, "tracked_bytes": 8*campaign.GIB}
            self.assertEqual("growth_budget_headroom", campaign.budget_reason(plan, state, storage))

    def test_metadata_and_raw_manifest_tampering_are_rejected(self):
        with unit_directory() as root, environment(root):
            path = campaign.create_campaign("pilot", 1, 123)
            campaign.run_campaign(path, max_sessions=1)
            file = Path(campaign.read(path / "state.json")["sessions"][0]["run_path"]) / "manifest.json"
            file.write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Run binding changed"):
                campaign.verify_campaign(path)

    def test_foreign_batch_is_not_overwritten_and_live_recovery_is_refused(self):
        with unit_directory() as root, environment(root):
            path = campaign.create_campaign("pilot", 1, 123)
            owner = {"kind": "collection-campaign", "pid": os.getpid(), "study_path": str(path)}
            atomic_json(campaign.BATCH_LOCK, owner)
            with self.assertRaisesRegex(ValueError, "Environment is owned"):
                campaign.run_campaign(path)
            with patch.object(campaign, "command", return_value="alive"), patch.object(campaign.os, "kill", return_value=None):
                with self.assertRaisesRegex(ValueError, "still alive"):
                    campaign.recover_campaign(path)
            self.assertEqual(owner, campaign.read(campaign.BATCH_LOCK))

    def test_dead_owner_before_first_journal_becomes_interrupted_not_resumable(self):
        with unit_directory() as root, environment(root):
            path = campaign.create_campaign("pilot", 1, 123)
            atomic_json(campaign.BATCH_LOCK, {"kind": "collection-campaign", "pid": 99999999, "study_path": str(path)})
            with patch.object(campaign.os, "kill", side_effect=ProcessLookupError):
                result = campaign.recover_campaign(path)
            self.assertEqual("interrupted", result["status"])
            self.assertFalse(campaign.BATCH_LOCK.exists())
            self.assertTrue(campaign.verify_campaign(path)["integrity_passed"])

    def test_healthy_audit_rejects_warmup_errors_duplicates_and_missing_requests(self):
        config = campaign.config_for(campaign.design("pilot", 1, 123)[0], "name", "pilot")
        rows = [{**row, "scheduled_unix_ns": row["offset_ns"], "started_unix_ns": row["offset_ns"],
            "finished_unix_ns": row["offset_ns"]+1, "http_status": 200, "outcome": "http"} for row in build_plan(config)]
        self.assertTrue(campaign.audit_session(config, {}, rows)["passed"])
        for bad in (rows[:-1], [rows[0], *rows[1:-1], rows[0]], [{**rows[0], "http_status": 500}, *rows[1:]]):
            self.assertFalse(campaign.audit_session(config, {}, bad)["passed"])


if __name__ == "__main__":
    unittest.main()
