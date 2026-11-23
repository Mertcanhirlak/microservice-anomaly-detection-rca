import copy
import hashlib
import json
import os
import unittest
import zipfile
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from experiments.engine import Runner
from experiments.fault_plan import DEFAULT_SPEC, config_for, file_hash, read
from experiments.fault_processing import COUNT_NAMES, aggregate, process_study
from experiments.fault_quality import audit_http, iso_ns
from experiments.fault_study import EXPECTED_DB, check_stack, disjoint_capture, preflight, recover_study, run_study, verify_collection
from experiments.protocol import SERVICES, atomic_json, build_plan, digest
from experiments.tests.test_protocol import unit_directory


def stamp(ns):
    return datetime.fromtimestamp(ns//1_000_000_000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")+f".{ns%1_000_000_000:09d}Z"


def http_fixture(scenario="transfer-error"):
    spec = read(DEFAULT_SPEC)
    row = next(row for row in spec["sessions"] if row["scenario"] == scenario and row["rps"] == 1)
    config = config_for(spec, row, "unit")
    measurement = 1_700_000_100_000_000_000
    begin, end = measurement+60_000_000_000, measurement+120_000_000_000
    manifest = {"measurement_start_unix_ns": measurement, "fault_start_unix_ns": begin, "fault_end_unix_ns": end, "fault_lease_id": "lease"}
    rows, hits = [], []
    for item in build_plan(config):
        start = measurement+item["offset_ns"]+1_000_000
        applied = begin <= start < end and (scenario == "account-delay" or item["action"] == "transfer")
        finish = start+(710_000_000 if applied and scenario == "account-delay" else 10_000_000)
        rows.append({**item, "started_unix_ns": start, "finished_unix_ns": finish, "scheduled_unix_ns": measurement+item["offset_ns"],
                     "outcome": "http", "http_status": 503 if applied and scenario == "transfer-error" else 200})
        if applied:
            hits.append(start)
    receipt = {"leaseId": "lease", "service": config["fault"]["target"], "hitCount": len(hits),
               "firstAppliedAtUtc": stamp(min(hits)), "lastAppliedAtUtc": stamp(max(hits)), "recordedAtUtc": stamp(end+1_000_000_000)}
    return config, manifest, rows, receipt


class FaultHttpTests(unittest.TestCase):
    def test_both_treatments_and_exact_request_inventory_are_accepted(self):
        for scenario in ("account-delay", "transfer-error"):
            with self.subTest(scenario=scenario):
                result = audit_http(*http_fixture(scenario))
                self.assertTrue(result["passed"], result)
                self.assertEqual((330, 240, 0), (result["planned_requests"], result["measured_requests"], result["generator_drops"]))

    def test_rejects_failed_reads_healthy_errors_and_successful_interior_transfers(self):
        config, manifest, rows, receipt = http_fixture()
        targets = [(next(r for r in rows if r["action"] != "transfer"), 503),
                   (rows[0], 500), (next(r for r in rows if r["http_status"] == 503), 200)]
        for target, code in targets:
            changed = copy.deepcopy(rows)
            next(r for r in changed if r["seq"] == target["seq"])["http_status"] = code
            self.assertFalse(audit_http(config, manifest, changed, receipt)["passed"])

    def test_boundary_transfer_error_can_finish_after_treatment(self):
        config, manifest, rows, receipt = http_fixture()
        target = next(r for r in reversed(rows) if r["http_status"] == 503)
        target["finished_unix_ns"] = manifest["fault_end_unix_ns"]+1_000_000
        self.assertTrue(audit_http(config, manifest, rows, receipt)["passed"])

    def test_stale_wrong_service_outside_time_or_incomplete_receipt_is_rejected(self):
        config, manifest, rows, receipt = http_fixture()
        for delta in ({"leaseId": "old"}, {"service": "bank-account"}, {"firstAppliedAtUtc": stamp(manifest["fault_start_unix_ns"]-1)},
                      {"hitCount": receipt["hitCount"]-1}, {"recordedAtUtc": "invalid"}):
            self.assertFalse(audit_http(config, manifest, rows, {**receipt, **delta})["passed"])

    def test_missing_duplicate_dropped_or_transport_failed_request_is_rejected(self):
        config, manifest, rows, receipt = http_fixture()
        dropped = copy.deepcopy(rows)
        dropped[0] = {key: value for key, value in dropped[0].items() if key not in {"started_unix_ns", "finished_unix_ns"}}
        dropped[0]["outcome"] = "generator_drop"
        transport = copy.deepcopy(rows)
        transport[0].update(outcome="transport_error", http_status=None)
        for changed in (rows[:-1], [rows[0], *rows[1:-1], rows[0]], dropped, transport):
            self.assertFalse(audit_http(config, manifest, changed, receipt)["passed"])

    def test_datetime_parser_preserves_nanosecond_boundaries_and_timezone(self):
        self.assertEqual(123456789, iso_ns("1970-01-01T00:00:00.123456789Z"))
        self.assertEqual(123456700, iso_ns("1970-01-01T03:00:00.1234567+03:00"))


class FaultCollectionTests(unittest.TestCase):
    def test_existing_runner_rejects_another_batch_owner_before_creating_run(self):
        with unit_directory() as directory:
            root = Path(directory)
            config, _, _, _ = http_fixture()
            atomic_json(root / "config.json", config)
            control = root / "control"
            atomic_json(control / "fault-study.lock", {"pid": os.getpid()+10000})
            with patch("experiments.engine.CONTROL", control), patch("experiments.engine.RUNS", root / "runs"):
                runner = Runner(root / "config.json")
                with self.assertRaisesRegex(RuntimeError, "fault study owns"):
                    runner.run_session()
                self.assertFalse(runner.run.exists())

    def test_reused_process_or_changed_image_is_rejected(self):
        stack = {name: {"started_at": "original", "image_id": name, "status": "running"} for name in SERVICES}
        images = {name: name for name in SERVICES}
        with self.assertRaisesRegex(ValueError, "reused"):
            check_stack(stack, images, {(next(iter(SERVICES)), "original")})
        with self.assertRaisesRegex(ValueError, "image/status"):
            check_stack(stack, {name: "different" for name in SERVICES}, set())

    def test_fresh_process_identity_does_not_allow_overlapping_historical_capture(self):
        history = {"capture_intervals": [{"start_unix_ns": 10, "end_unix_ns": 20}]}
        self.assertFalse(disjoint_capture({"capture_start_unix_ns": 15, "capture_end_unix_ns": 25}, history))
        self.assertTrue(disjoint_capture({"capture_start_unix_ns": 20, "capture_end_unix_ns": 25}, history))

    def test_previous_test_metadata_cannot_be_silently_omitted(self):
        with self.assertRaisesRegex(ValueError, "cannot be omitted"):
            preflight("unused-study", "unused-proof", [])

    def fake_batch(self, root, fail=False, tamper=None):
        spec = read(DEFAULT_SPEC)
        study = root / "study"
        study.mkdir()
        design = []
        for row in spec["sessions"]:
            file = study / f"session-{row['ordinal']:02d}.json"
            config = config_for(spec, row, study.name)
            atomic_json(file, config)
            design.append({**row, "config_path": str(file), "plan_sha256": digest(build_plan(config))})
        plan = {"design": design, "frozen_model": {"binding": {"bundle_path": "frozen", "frozen_at_utc": "1970-01-01T00:00:00Z"}, "application_images": {name: name for name in SERVICES}}}
        atomic_json(study / "study.json", plan)
        atomic_json(study / "design-spec.json", spec)
        (study / "planning-sources.zip").write_bytes(b"original planning archive")
        proof = root / "proof.json"
        atomic_json(proof, {"passed": True})
        original = (study / "study.json").read_bytes()
        counter = {"session": 0, "calls": 0}
        def snapshot():
            index = counter["calls"]//2+1
            counter["calls"] += 1
            return {"host": {"cpu_load_percent": 1}, "stack": {name: {"image_id": name, "image_tag": name, "started_at": f"new-{index}", "status": "running"} for name in SERVICES}}
        initial = {name: {"image_id": name, "started_at": "old", "status": "running"} for name in SERVICES}
        def source(destination):
            with zipfile.ZipFile(destination, "w") as archive:
                archive.writestr("code.py", b"original")
            hashes = {"code.py": hashlib.sha256(b"original").hexdigest()}
            return {"fingerprint": digest(hashes), "files_sha256": hashes}
        class FakeRunner:
            def __init__(self, file):
                file = Path(file)
                self.config = read(file)
                self.plan = build_plan(self.config)
                self.ordinal = int(file.stem.split("-")[-1])
                self.run = root / "runs" / str(self.ordinal)
            def run_session(self):
                counter["session"] += 1
                self.run.mkdir(parents=True)
                hashes = {"code.py": hashlib.sha256(b"original").hexdigest()}
                stack = {name: {"image_id": name, "image_tag": name, "started_at": f"new-{self.ordinal}", "status": "running"} for name in SERVICES}
                atomic_json(self.run / "manifest.json", {"config": self.config, "stack_before": stack, "source": {"fingerprint": digest(hashes)}, "capture_start_unix_ns": 1_700_000_000_000_000_000, "capture_end_unix_ns": 1_700_000_330_000_000_000})
                atomic_json(self.run / "seal.json", {})
                atomic_json(self.run / "labels/fault-receipt.json", {})
                (self.run / "requests.jsonl").write_text("")
                return self.run, {}
        with ExitStack() as patches:
            for name, value in {"preflight": {"history": {"processes": [], "groups": []}, "study_sha256": file_hash(study / "study.json"), "database": EXPECTED_DB, "stack": initial},
                                "load_plan": (plan, spec), "ensure_ready": None, "command": "", "database_state": EXPECTED_DB,
                                "validate": {"status": "completed", "integrity_passed": True, "quality_passed": True},
                                "frozen_context": plan["frozen_model"], "audit_http": {"passed": not fail}}.items():
                patches.enter_context(patch("experiments.fault_study."+name, return_value=value))
            patches.enter_context(patch("experiments.fault_study.BATCH_LOCK", root / "control/fault-study.lock"))
            patches.enter_context(patch("experiments.fault_study.CONTROL", root / "control"))
            patches.enter_context(patch("experiments.fault_study.LOCK", root / "control/experiment.lock"))
            patches.enter_context(patch("experiments.fault_study.RUNS", root / "runs"))
            patches.enter_context(patch("experiments.fault_study.historical_context", return_value={"processes": [], "groups": []}))
            patches.enter_context(patch("experiments.fault_study.host_context", side_effect=snapshot))
            patches.enter_context(patch("experiments.fault_study.source_snapshot", side_effect=source))
            patches.enter_context(patch("experiments.fault_study.Runner", FakeRunner))
            patches.enter_context(patch("builtins.print"))
            if fail:
                with self.assertRaisesRegex(ValueError, "no retry"):
                    run_study(study, proof, [])
            else:
                run_study(study, proof, [])
                if tamper == "seal-inventory":
                    seal = read(study / "collection-seal.json")
                    seal["files_sha256"].pop("collection-sources.zip")
                    atomic_json(study / "collection-seal.json", seal)
                    with self.assertRaisesRegex(ValueError, "seal inventory"):
                        verify_collection(study, proof)
                elif tamper == "reused-context":
                    file = study / "context-02-before.json"
                    context = read(file)
                    context["stack"][next(iter(SERVICES))]["started_at"] = "new-1"
                    atomic_json(file, context)
                    seal = read(study / "collection-seal.json")
                    seal["files_sha256"][file.name] = file_hash(file)
                    atomic_json(study / "collection-seal.json", seal)
                    with self.assertRaisesRegex(ValueError, "reused"):
                        verify_collection(study, proof)
                else:
                    verified = verify_collection(study, proof)
                    self.assertEqual(6, verified["context_audit"]["test_lifecycle_groups"])
        self.assertEqual(original, (study / "study.json").read_bytes())
        self.assertFalse((root / "control/fault-study.lock").exists())
        return read(study / "collection.json"), counter["session"]

    def test_six_session_orchestration_preserves_preregistration_and_seals_collection(self):
        with unit_directory() as directory:
            record, count = self.fake_batch(Path(directory))
            self.assertEqual(("completed", 6, 6), (record["status"], len(record["sessions"]), count))

    def test_first_fault_quality_failure_stops_without_retry_or_omission(self):
        with unit_directory() as directory:
            record, count = self.fake_batch(Path(directory), fail=True)
            self.assertEqual(("failed", 1, 1), (record["status"], len(record["sessions"]), count))

    def test_collection_verifier_rejects_missing_seal_entries(self):
        with unit_directory() as directory:
            self.fake_batch(Path(directory), tamper="seal-inventory")

    def test_resealed_context_still_cannot_reuse_an_earlier_process(self):
        with unit_directory() as directory:
            self.fake_batch(Path(directory), tamper="reused-context")

    def test_partial_collection_is_rejected_before_processing_outputs_are_created(self):
        with unit_directory() as directory:
            root = Path(directory)
            with patch("experiments.fault_processing.verify_collection", side_effect=ValueError("Complete six-session collection required")):
                with self.assertRaisesRegex(ValueError, "Complete six-session"):
                    process_study(root / "study", root / "proof", *(root / name for name in ("prepared", "features", "evaluation", "report.json")))
            self.assertEqual([], list(root.iterdir()))

    def test_recovery_refuses_a_live_owner_without_touching_locks(self):
        with unit_directory() as directory:
            root = Path(directory)
            lock = root / "lock"
            atomic_json(lock, {"pid": os.getpid(), "study_path": str(root)})
            with patch("experiments.fault_study.BATCH_LOCK", lock), patch("experiments.fault_study.command", return_value="alive"):
                with self.assertRaisesRegex(ValueError, "still alive"):
                    recover_study(root)
            self.assertTrue(lock.exists())

    def test_recovery_before_first_journal_write_preserves_plan_and_marks_partial(self):
        with unit_directory() as directory:
            root = Path(directory)
            atomic_json(root / "study.json", {"design": []})
            original = (root / "study.json").read_bytes()
            lock = root / "lock"
            atomic_json(lock, {"pid": os.getpid()+10000, "study_path": str(root)})
            with patch("experiments.fault_study.BATCH_LOCK", lock), patch("experiments.fault_study.LOCK", root / "no-run-lock"), patch("experiments.fault_study.command", return_value=""), patch("experiments.fault_study.os.kill", side_effect=ProcessLookupError):
                result = recover_study(root)
            self.assertFalse(result["accepted_for_evaluation"])
            self.assertEqual(original, (root / "study.json").read_bytes())
            self.assertFalse(lock.exists())

    def test_recovery_after_completed_seal_rechecks_collection_before_accepting(self):
        with unit_directory() as directory:
            root = Path(directory)
            lock = root / "lock"
            pid = os.getpid()+10000
            atomic_json(lock, {"pid": pid, "study_path": str(root)})
            atomic_json(root / "collection.json", {"owner_pid": pid, "status": "completed", "sessions": [1]*6, "preregistration_proof": {"path": "original-proof"}})
            atomic_json(root / "collection-seal.json", {"files_sha256": {"collection.json": file_hash(root / "collection.json")}})
            with patch("experiments.fault_study.BATCH_LOCK", lock), patch("experiments.fault_study.LOCK", root / "no-run-lock"), patch("experiments.fault_study.command", return_value=""), patch("experiments.fault_study.os.kill", side_effect=ProcessLookupError), patch("experiments.fault_study.collection_files", return_value=["collection.json"]), patch("experiments.fault_study.verify_collection", return_value={"passed": True}) as verify:
                result = recover_study(root)
                verify.assert_called_once_with(root, "original-proof")
            self.assertTrue(result["accepted_for_evaluation"])
            self.assertFalse(lock.exists())


class FaultSummaryTests(unittest.TestCase):
    def test_missing_decisions_are_neither_silently_missed_nor_removed_from_denominator(self):
        rows = []
        for values in ({"true_positive": 1, "false_negative": 1}, {"false_negative": 2}, {"abstained_positive": 2}):
            counts = {name: 0 for name in COUNT_NAMES}
            counts.update(positive_windows=2, total_windows=4, negative_windows=1, true_negative=1, excluded_recovery_or_unknown=1)
            counts.update(values)
            rows.append({"system": counts, "system_windows": [{"phase": "recovery_unknown", "alarm": True}]})
        summary = aggregate(rows)
        self.assertEqual((1, 1, 1), tuple(summary[name] for name in ("sessions_with_injection_alarm", "sessions_without_alarm_all_positive_decisions_available", "sessions_without_alarm_some_positive_decisions_unavailable")))
        self.assertAlmostEqual(1/6, summary["positive_alarm_fraction_including_abstentions"])
        self.assertAlmostEqual(4/6, summary["positive_decision_coverage"])
        self.assertAlmostEqual(1/4, summary["recall_among_decided_positive"])
        self.assertEqual(0, summary["sessions_with_pre_injection_alarm"])
