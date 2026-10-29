import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT.parent / "tmp/research_runtime"))
import pyarrow as pa
import pyarrow.parquet as pq
from experiments.tests.test_protocol import unit_directory
from ml_data.catalog import partition_catalog
from ml_data.prepare import METRICS, SPANS, MetricAudit, TableWriter, build
from ml_data.readers import bank_spans, metric_value, rca_metrics, rca_spans, service_name


def span(status=None):
    return {"traceID": "0000000000123", "spanID": "000012", "parentSpanID": "000011",
        "serviceName": "frontendservice", "operationName": "Checkout", "startTime": 1705353846065999,
        "startTimeMillis": 1705353846065, "duration": 4133, "statusCode": status}


class ReaderTests(unittest.TestCase):
    def test_bank_instrumentation_scope_is_recovered_from_sealed_raw_spans(self):
        with unit_directory() as directory:
            path = Path(directory)
            (path / "raw").mkdir()
            (path / "normalized").mkdir()
            raw = {"resourceSpans": [{"scopeSpans": [{"scope": {"name": "Microsoft.AspNetCore", "version": "8.0"},
                "spans": [{"traceId": "a"*32, "spanId": "b"*16}]}]}]}
            (path / "raw/traces.otlp.jsonl").write_text(json.dumps(raw)+"\n")
            normalized = {"trace_id": "a"*32, "span_id": "b"*16, "parent_span_id": "", "service_name": "bank-gateway",
                "service_instance_id": "i", "http_status_code": 200, "name": "GET /api", "kind": 2,
                "start_time_unix_ns": 10, "end_time_unix_ns": 20, "status_code": 0}
            (path / "normalized/spans.jsonl").write_text(json.dumps(normalized)+"\n")
            result = list(bank_spans(path))[0]
            self.assertEqual("Microsoft.AspNetCore", result["scope_name"])
            self.assertEqual("8.0", result["scope_version"])

    def test_large_integers_and_explicit_missing_values_are_lossless(self):
        self.assertEqual(9007199254740993, metric_value(9007199254740993)["value_int"])
        self.assertFalse(metric_value(None)["observed"])
        self.assertFalse(metric_value(float("nan"))["observed"])
        self.assertFalse(metric_value("Infinity")["observed"])
        self.assertEqual(0, metric_value(0)["value_int"])
        self.assertTrue(metric_value(0)["observed"])

    def test_alias_is_scoped_to_online_boutique(self):
        self.assertEqual("frontend", service_name("frontendservice", "ob"))
        self.assertEqual("frontendservice", service_name("frontendservice", "tt"))

    def test_rca_time_precision_ids_and_unknown_status_survive(self):
        with unit_directory() as directory:
            path = Path(directory)
            pq.write_table(pa.Table.from_pylist([span()]), path / "traces.parquet")
            result = list(rca_spans(path, "ob"))[0]
            self.assertEqual(1705353846065999000, result["start_unix_ns"])
            self.assertEqual(4133000, result["duration_ns"])
            self.assertEqual("000012", result["span_id"])
            self.assertEqual("frontendservice", result["service_raw"])
            self.assertEqual("frontend", result["service"])
            self.assertIsNone(result["error_observed"])
            self.assertEqual("null", result["status_raw"])

    def test_zero_provider_status_does_not_imply_healthy_http_request(self):
        with unit_directory() as directory:
            path = Path(directory)
            pq.write_table(pa.Table.from_pylist([span(0), span(400)]), path / "traces.parquet")
            rows = list(rca_spans(path, "ob"))
            self.assertTrue(all(row["error_observed"] is None for row in rows))
            self.assertEqual(["0", "400"], [row["status_raw"] for row in rows])

    def test_missing_span_duration_never_becomes_zero(self):
        with unit_directory() as directory:
            path = Path(directory)
            row = span()
            row["duration"] = None
            pq.write_table(pa.Table.from_pylist([row]), path / "traces.parquet")
            result = list(rca_spans(path, "ob"))[0]
            self.assertIsNone(result["duration_ns"])
            self.assertIsNone(result["duration_raw"])

    def test_timestamp_disagreement_rejects_conversion(self):
        with unit_directory() as directory:
            path = Path(directory)
            row = span()
            row["startTimeMillis"] += 1
            pq.write_table(pa.Table.from_pylist([row]), path / "traces.parquet")
            with self.assertRaisesRegex(ValueError, "timestamp unit"):
                list(rca_spans(path, "ob"))

    def test_rca_missing_metric_is_retained_without_inventing_a_unit(self):
        with unit_directory() as directory:
            path = Path(directory)
            pq.write_table(pa.table({"time": [10, 11], "ts-order-service_cpu": [1., None]}), path / "metrics.parquet")
            rows = list(rca_metrics(path, "tt"))
            self.assertEqual(2, len(rows))
            self.assertEqual("ts-order-service", rows[0]["service"])
            self.assertIsNone(rows[0]["unit"])
            self.assertFalse(rows[1]["observed"])
            self.assertEqual(11000000000, rows[1]["timestamp_unix_ns"])

    def test_overlapping_sessions_cannot_cross_partition_boundaries(self):
        base = {"system": "ob", "dataset": "RE2-OB", "normal_timesteps": 10, "has_traces": True}
        cases = [{**base, "case": "a", "time_start": 10, "time_end": 20, "repetition": 1},
            {**base, "case": "b", "time_start": 20, "time_end": 30, "repetition": 2},
            {**base, "case": "c", "time_start": 40, "time_end": 50, "repetition": 3}]
        rows = partition_catalog(cases)
        self.assertEqual(rows[0]["split_group"], rows[1]["split_group"])
        self.assertEqual("quarantined_overlap_role_conflict", rows[0]["role"])
        self.assertEqual("test", rows[2]["role"])

    def test_no_healthy_prefix_is_never_reported_as_available(self):
        rows = partition_catalog([{"case": "x", "system": "ob", "dataset": "RE1-OB",
            "normal_timesteps": 0, "has_traces": False, "time_start": 1, "time_end": 2, "repetition": 1}])
        self.assertFalse(rows[0]["healthy_prefix_available"])

    def test_quality_gap_does_not_fill_missing_observations(self):
        audit = MetricAudit()
        for timestamp, observed in ((10, True), (20, False), (40, True)):
            audit.add({"timestamp_unix_ns": timestamp, "service": "bank-account", "metric": "memory", "observed": observed})
        row = audit.export()[0]
        self.assertEqual((3, 2, 1, 30), (row["records"], row["observed"], row["explicit_missing"], row["max_observed_gap_ns"]))

    def test_parquet_schema_retains_integer_precision_and_separates_labels(self):
        self.assertFalse({"root_service", "fault_type", "inject_start_unix_ns", "role"} & set(METRICS.names+SPANS.names))
        with unit_directory() as directory:
            path = Path(directory) / "metrics.parquet"
            writer = TableWriter(path, METRICS)
            writer.add({"timestamp_unix_ns": 1705353846065999000, **metric_value(9007199254740993)})
            writer.close()
            result = pq.read_table(path).to_pylist()[0]
            self.assertEqual(9007199254740993, result["value_int"])

    def test_source_and_existing_output_directories_are_protected(self):
        with unit_directory() as directory:
            source = Path(directory)
            for output in (source, source / "child"):
                with self.assertRaisesRegex(ValueError, "separate output"):
                    build(output, source)


if __name__ == "__main__":
    unittest.main()
