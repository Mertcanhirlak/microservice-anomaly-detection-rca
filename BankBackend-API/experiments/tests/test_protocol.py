import base64
import copy
import json
import tempfile
import unittest
import shutil
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from experiments import archive
from experiments import engine
from experiments.engine import FaultLease, seal, validate
from experiments.protocol import (REPO, atomic_json, build_plan, digest, dispatch_allowed, load_config, request_identity)


@contextmanager
def unit_directory():
    root = (REPO / "validation/experiment-unit-temp").resolve()
    root.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix="unit-", dir=root)).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Temporary test path escaped the workspace")
    try:
        yield str(path)
    finally:
        # Validate the final absolute path before recursive cleanup on Windows.
        if not path.resolve().is_relative_to(root) or not path.name.startswith("unit-"):
            raise ValueError("Refusing unsafe temporary cleanup")
        shutil.rmtree(path)


def resource():
    return {"attributes": [{"key": "service.name", "value": {"stringValue": "bank-account"}}]}


def trace_document(start=10, end=20):
    return {"resourceSpans": [{"resource": resource(), "scopeSpans": [{"scope": {"name": "Test"}, "spans": [{
        "traceId": "A"*32, "spanId": "B"*16, "parentSpanId": "C"*16, "name": "request", "kind": 2,
        "startTimeUnixNano": str(start), "endTimeUnixNano": str(end)}]}]}]}


class ProtocolTests(unittest.TestCase):
    def test_expired_fault_is_reusable_but_mid_run_ownership_change_is_rejected(self):
        with unit_directory() as directory:
            control = Path(directory)
            lock = control / "experiment.lock"
            manifest = {"run_id": "run", "run_path": directory, "config": {"fault": {
                "target": "bank-transfer", "kind": "error"}}, "fault_lease_id": "new",
                "fault_start_unix_ns": time.time_ns()+10_000_000_000,
                "fault_end_unix_ns": time.time_ns()+20_000_000_000}
            atomic_json(lock, {"run_id": "run"})
            path = control / "transfer-fault.json"
            atomic_json(path, {"leaseId": "old", "expiresAtUtc": "2000-01-01T00:00:00Z"})
            with patch.object(engine, "CONTROL", control), patch.object(engine, "LOCK", lock):
                lease = FaultLease(manifest)
                lease._write()
                self.assertEqual("new", json.loads(path.read_text())["leaseId"])
                atomic_json(path, {"leaseId": "other", "expiresAtUtc": "2000-01-01T00:00:00Z"})
                with self.assertRaisesRegex(RuntimeError, "ownership changed"):
                    lease._write()

    def test_atomic_control_update_retries_transient_windows_reader_lock(self):
        with unit_directory() as directory:
            target = Path(directory) / "control.json"
            target.write_text('{"old":true}')
            original = Path.replace
            calls = []
            def replace(path, destination):
                calls.append(1)
                if len(calls) == 1:
                    self.assertEqual({"old": True}, json.loads(target.read_text()))
                    raise PermissionError("reader holds Windows bind mount")
                return original(path, destination)
            with patch.object(Path, "replace", replace), patch("experiments.protocol.time.sleep"):
                atomic_json(target, {"new": True})
            self.assertEqual(2, len(calls))
            self.assertEqual({"new": True}, json.loads(target.read_text()))
            self.assertEqual([], list(Path(directory).glob("*.tmp")))

    def test_persistent_write_denial_is_bounded_and_keeps_previous_control(self):
        with unit_directory() as directory:
            target = Path(directory) / "control.json"
            target.write_text('{"old":true}')
            with patch.object(Path, "replace", side_effect=PermissionError("denied")) as replace, patch("experiments.protocol.time.sleep"):
                with self.assertRaises(PermissionError):
                    atomic_json(target, {"new": True})
            self.assertEqual(7, replace.call_count)
            self.assertEqual({"old": True}, json.loads(target.read_text()))
            self.assertEqual([], list(Path(directory).glob("*.tmp")))

    def test_same_seed_keeps_workload_identical_when_only_fault_changes(self):
        healthy = load_config(REPO / "experiments/configs/pilot-healthy.json")
        delayed = load_config(REPO / "experiments/configs/pilot-account-delay.json")
        self.assertEqual(build_plan(healthy), build_plan(delayed))
        self.assertEqual(digest(build_plan(healthy)), digest(build_plan(delayed)))

    def test_new_seed_changes_plan_but_never_duplicates_schedule_boundaries(self):
        config = load_config(REPO / "experiments/configs/pilot-variable-traffic.json")
        plan = build_plan(config)
        self.assertEqual(130, len(plan))
        self.assertEqual(130, len({row["offset_ns"] for row in plan}))
        self.assertEqual([row["offset_ns"] for row in plan], sorted(row["offset_ns"] for row in plan))
        other = copy.deepcopy(config)
        other["seed"] += 1
        self.assertNotEqual(plan, build_plan(other))
        self.assertEqual(60, sum(30e9 <= row["offset_ns"] < 60e9 for row in plan))

    def test_bounded_open_loop_records_capacity_and_lag_instead_of_queuing(self):
        self.assertEqual((False, "in_flight_limit"), dispatch_allowed(100, 100, 8, 8, 20))
        self.assertEqual((False, "dispatch_lag"), dispatch_allowed(121, 100, 0, 8, 20))
        self.assertEqual((True, None), dispatch_allowed(119, 100, 7, 8, 20))

    def test_run_namespaces_keep_idempotency_keys_distinct(self):
        first = request_identity("11111111-1111-1111-1111-111111111111", 0)
        self.assertEqual(first, request_identity("11111111-1111-1111-1111-111111111111", 0))
        self.assertNotEqual(first, request_identity("22222222-2222-2222-2222-222222222222", 0))
        self.assertEqual((36, 32, 16), tuple(map(len, first)))

    def test_invalid_traffic_gap_and_nan_mix_are_rejected(self):
        base = json.loads((REPO / "experiments/configs/pilot-healthy.json").read_text())
        with unit_directory() as directory:
            path = Path(directory) / "input.json"
            invalid = copy.deepcopy(base)
            invalid["traffic"][0]["start_seconds"] = 1
            path.write_text(json.dumps(invalid))
            with self.assertRaises(ValueError):
                load_config(path)
            invalid = copy.deepcopy(base)
            invalid["mix"]["transfer"] = float("nan")
            path.write_text(json.dumps(invalid))
            with self.assertRaises(ValueError):
                load_config(path)

    def test_span_selection_uses_overlap_and_preserves_nanosecond_precision(self):
        start = 1793120000123456789
        document = trace_document(start, start+100)
        selected, rows = archive.select_batch(document, "traces", start+50, start+200)
        self.assertIsNotNone(selected)
        self.assertEqual(start, rows[0]["start_time_unix_ns"])
        self.assertEqual("a"*32, rows[0]["trace_id"])
        self.assertEqual([], archive.select_batch(document, "traces", start+101, start+200)[1])

    def test_protobuf_json_base64_is_case_sensitive(self):
        raw = bytes(range(16))
        encoded = base64.b64encode(raw).decode()
        self.assertEqual(raw.hex(), archive.identifier(encoded, 32))

    def test_missing_metric_samples_are_not_forward_filled_or_zero_filled(self):
        document = {"resourceMetrics": [{"resource": resource(), "scopeMetrics": [{"scope": {"name": "Test"},
            "metrics": [{"name": "bank.process.memory", "unit": "By", "gauge": {"dataPoints": [
                {"timeUnixNano": "10", "asInt": "9007199254740993"}, {"timeUnixNano": "30", "asInt": "42"}]}}]}]}]}
        selected, rows = archive.select_batch(document, "metrics", 15, 25)
        self.assertIsNone(selected)
        self.assertEqual([], rows)
        selected, rows = archive.select_batch(document, "metrics", 0, 31)
        self.assertEqual([10, 30], [row["time_unix_ns"] for row in rows])
        self.assertEqual(9007199254740993, rows[0]["value"])

    def test_counter_temporality_and_histogram_buckets_survive_normalization(self):
        counter = archive.metric_row({"service.name": "bank-account"}, {"name": "counter", "sum": {
            "aggregationTemporality": 2, "isMonotonic": True}}, "sum", {"timeUnixNano": "20", "startTimeUnixNano": "1", "asInt": "12"}, {})
        self.assertTrue(counter["is_monotonic"])
        self.assertEqual((2, 1, 12), (counter["temporality"], counter["start_time_unix_ns"], counter["value"]))
        histogram = archive.metric_row({"service.name": "bank-account"}, {"name": "duration", "unit": "s", "histogram": {"aggregationTemporality": 2}},
            "histogram", {"timeUnixNano": "20", "count": "2", "sum": 0.7, "bucketCounts": ["1", "1"], "explicitBounds": [0.5]}, {})
        self.assertEqual(["1", "1"], histogram["distribution"]["bucketCounts"])
        self.assertIsNone(histogram["value"])

    def test_rotated_duplicates_and_partial_tail_are_reported_without_inventing_records(self):
        with unit_directory() as directory:
            root = Path(directory)
            source = root / "source"
            (source / "traces").mkdir(parents=True)
            (source / "metrics").mkdir()
            (source / "traces/bank-account.jsonl").write_text(json.dumps(trace_document())+"\n"+'{"resourceSpans":')
            (source / "traces/bank-account-old.jsonl").write_text(json.dumps(trace_document())+"\n")
            run = root / "run"
            run.mkdir()
            with patch.object(archive, "ARCHIVE", source):
                result = archive.extract(run, 0, 30)
            self.assertEqual(1, result["traces_count"])
            self.assertEqual(1, result["duplicates"]["traces"])
            self.assertEqual(0, result["conflicts"]["traces"])
            self.assertEqual(1, result["partial_tails"])

    def test_modified_artifact_fails_integrity_before_quality_evaluation(self):
        with unit_directory() as directory:
            run = Path(directory)
            (run / "manifest.json").write_text('{"status":"aborted"}')
            (run / "requests.jsonl").write_text("original\n")
            seal(run)
            (run / "requests.jsonl").write_text("modified\n")
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                validate(run)


if __name__ == "__main__":
    unittest.main()
