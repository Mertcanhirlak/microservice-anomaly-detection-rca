"""Regression for a real warmup trace crossing the measurement boundary."""
import copy
import unittest
from pathlib import Path
from unittest.mock import patch

from experiments import archive
from experiments.protocol import SERVICES, atomic_json
from experiments.tests.test_protocol import unit_directory


class CpuReceiptTests(unittest.TestCase):
    def test_zero_throttling_still_requires_verified_mild_cpu_quota(self):
        config = {"fault": {"kind": "cpu_quota", "target": "bank-account", "quota_us": 30000}}
        point = {"quota": 30000, "period": 100000, "stats": {"nr_throttled": 8}}
        receipt = {"leaseId": "capture", "hitCount": 0, "service": "bank-account", "kind": "cpu_quota",
                   "status": "completed", "active": point, "late": point, "throttling_delta": {"nr_throttled": 0}}
        confirm = archive.fault_application_confirmed
        self.assertFalse(confirm(config, receipt, "capture"))
        mild = {**config, "accept_zero_cpu_pressure": True}
        self.assertTrue(confirm(mild, receipt, "capture"))
        self.assertFalse(confirm(mild, receipt, "different-capture"))
        self.assertFalse(confirm(mild, {**receipt, "late": {**point, "quota": 60000}}, "capture"))
        self.assertFalse(confirm(mild, {**receipt, "throttling_delta": {"nr_throttled": 2}}, "capture"))
        self.assertFalse(confirm(mild, {**receipt, "status": "running"}, "capture"))
        self.assertTrue(confirm(config, {**receipt, "hitCount": 1}, "capture"))


class ArchiveIngressQualityTests(unittest.TestCase):
    def evaluate(self, *, ingress_offset=-6_000_000, extra=None, dropped_warmup=False, reverse=False):
        begin = 1_000_000_000
        rows = [
            {"seq": 0, "offset_ns": -27_000_000, "action": "transfer", "outcome": "generator_drop" if dropped_warmup else "http",
                "http_status": 200, "trace_id": "warmup", "started_unix_ns": begin-26_000_000,
                "finished_unix_ns": begin+80_000_000, "latency_ns": 106_000_000},
            {"seq": 1, "offset_ns": 1_000_000_000, "action": "transfer", "outcome": "http", "http_status": 200,
                "trace_id": "measured", "started_unix_ns": begin+1_000_000_000,
                "finished_unix_ns": begin+1_100_000_000, "latency_ns": 100_000_000}]
        ingress = {"trace_id": "warmup", "service_name": "bank-gateway", "kind": 2,
            "http_method": "POST", "start_time_unix_ns": begin+ingress_offset}
        proxy = {**ingress, "http_method": None, "start_time_unix_ns": begin+700_000}
        spans = [ingress, proxy]+[{"trace_id": "measured", "service_name": service, "kind": 2,
            "http_method": "POST", "start_time_unix_ns": begin+1_000_000_000} for service in SERVICES]
        if extra:
            spans.append({**ingress, "trace_id": "unknown", "start_time_unix_ns": begin+2_000_000_000, **extra})
        if reverse:
            spans.reverse()
        metrics = [{"service_name": service, "name": name, "time_unix_ns": begin+second*1_000_000_000}
            for service in SERVICES for name in ("bank.process.cpu.time", "bank.process.memory", "bank.request.duration")
            for second in (0, 5, 10)]
        manifest = {"measurement_start_unix_ns": begin, "measurement_end_unix_ns": begin+10_000_000_000,
            "planned_request_count": 2, "reconciliation": {"passed": True}, "cleanup": {"passed": True}}
        with unit_directory() as directory:
            run = Path(directory)
            atomic_json(run / "raw/prometheus-scrapes.json", {})
            inputs = {"requests.jsonl": rows, "spans.jsonl": spans, "metric-points.jsonl": metrics}
            with patch.object(archive, "read_jsonl", side_effect=lambda p: copy.deepcopy(inputs[p.name])):
                return archive.quality(run, manifest)

    def test_warmup_proxy_crossing_boundary_is_known_traffic(self):
        result = self.evaluate()
        self.assertTrue(result["passed"], result["errors"])
        self.assertEqual([], result["unplanned_gateway_trace_ids"])
        self.assertEqual(1, result["measured_requests"])

    def test_known_warmup_ingress_may_arrive_after_measurement_onset(self):
        result = self.evaluate(ingress_offset=1_000_000)
        self.assertTrue(result["passed"], result["errors"])

    def test_actual_unknown_http_ingress_remains_rejected(self):
        result = self.evaluate(extra={})
        self.assertTrue(result["passed"])
        result = self.evaluate(extra={"http_method": "GET"})
        self.assertEqual(["unknown"], result["unplanned_gateway_trace_ids"])
        self.assertIn("unplanned_gateway_traffic_during_measurement", result["errors"])

    def test_dropped_warmup_record_cannot_whitelist_real_traffic(self):
        result = self.evaluate(ingress_offset=1_000_000, dropped_warmup=True)
        self.assertIn("warmup", result["unplanned_gateway_trace_ids"])

    def test_proxy_children_and_export_order_do_not_change_ingress_checks(self):
        self.assertEqual(self.evaluate(), self.evaluate(reverse=True))


if __name__ == "__main__":
    unittest.main()
