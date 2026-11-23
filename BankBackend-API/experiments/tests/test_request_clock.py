import io
import json
import unittest
from pathlib import Path
from urllib.error import URLError
from unittest.mock import patch

from experiments.engine import Runner
from experiments.collection_campaign import config_for, design
from experiments.protocol import atomic_json
from experiments.tests.test_protocol import unit_directory
from scripts.evaluate_dispatch_timing import spans, summarize


class RequestClockTests(unittest.TestCase):
    def test_latency_and_dispatch_use_the_same_high_resolution_clock_domain(self):
        with unit_directory() as root:
            file = Path(root) / "config.json"
            atomic_json(file, config_for(design("pilot", 1, 123)[0], "clock-test", "pilot"))
            runner = Runner(file)
            runner.manifest.update(fixtures=[{"id": 1}, {"id": 2}], measurement_start_unix_ns=1_000_000)
            runner.token = "test-token"
            output = io.StringIO()
            row = {"seq": 0, "sender_ordinal": 0, "action": "balance", "offset_ns": 0}
            with patch("experiments.engine.time.perf_counter_ns", side_effect=[1000, 1050, 1290, 1300]), patch(
                    "experiments.engine.time.monotonic_ns", side_effect=AssertionError("Coarse clock used")), patch(
                    "experiments.engine.http", return_value=(200, {}, {})):
                runner.execute_request(row, 900, output, dispatch_timing={"admission_checked_ns": 950, "enqueue_requested_ns": 970})
            record = json.loads(output.getvalue())
            self.assertEqual((300, 100), (record["latency_ns"], record["dispatch_lag_ns"]))
            self.assertEqual("perf_counter_ns", runner.manifest["timing_policy"]["client_clock"]["name"])
            self.assertEqual({"schedule_to_admission": 50, "admission_to_enqueue_request": 20,
                              "enqueue_request_to_worker": 30, "worker_start_to_http": 50,
                              "http_duration": 240, "schedule_to_worker": 100}, spans(record, 900, 80))
            self.assertEqual(1, len(summarize([(record, spans(record, 900, 80))], 80)["starts_after_admission_limit"]))

            with patch("experiments.engine.time.perf_counter_ns", side_effect=[1050, 1080, 1150, 1160]), patch(
                    "experiments.engine.http", side_effect=URLError("test error")):
                output = io.StringIO()
                runner.execute_request(row, 900, output, dispatch_timing={"admission_checked_ns": 950, "enqueue_requested_ns": 980})
            record = json.loads(output.getvalue())
            self.assertEqual("transport_error", record["outcome"])
            self.assertEqual(70, spans(record, 900, 80)["http_duration"])

    def test_drops_keep_admission_timestamp_and_have_no_worker_times(self):
        with unit_directory() as root:
            file = Path(root) / "config.json"
            atomic_json(file, config_for(design("pilot", 1, 123)[0], "clock-test", "pilot"))
            runner = Runner(file)
            runner.run = Path(root)
            runner.config.update(warmup_seconds=5, duration_seconds=30)
            runner.plan = [{"seq": 0, "offset_ns": 0, "action": "transfer"}]
            target = 5 * 10**9
            admission = target + 300 * 10**6
            end = 35 * 10**9
            with patch("experiments.engine.time.perf_counter_ns", side_effect=[0, admission, admission, end, end]), \
                 patch.object(runner, "save"), patch.object(runner, "write_manifest"), \
                 patch.object(runner, "fault_lease") as lease, patch.object(runner, "execute_request") as execute:
                lease.return_value.errors = []
                runner.traffic()
            execute.assert_not_called()
            record = json.loads((runner.run / "requests.jsonl").read_text(encoding="utf-8"))
            self.assertEqual({"scheduled_ns": target, "admission_checked_ns": admission}, record["dispatch_timing"])
            self.assertEqual({"schedule_to_admission": 300 * 10**6}, spans(record, target, 250 * 10**6))
            self.assertEqual("generator_drop", record["outcome"])

    def test_timing_rejects_out_of_order_values(self):
        row = {"outcome": "http", "dispatch_lag_ns": 10,
               "dispatch_timing": {"scheduled_ns": 100, "admission_checked_ns": 102, "enqueue_requested_ns": 111,
                                   "worker_started_ns": 110, "http_started_ns": 112, "http_finished_ns": 120}}
        with self.assertRaisesRegex(ValueError, "Monotonic timestamps"):
            spans(row, 100, 250)
