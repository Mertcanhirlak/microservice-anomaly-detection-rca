import copy
import json
from pathlib import Path
import tempfile
import unittest

from experiments.protocol import REPO
from ml_live.http_source import TRANSFER_RESPONSE_STAGE
from ml_live.stream import NS, WindowStream
from ml_live.tailer import JsonlTail
from ml_live.tests.test_http_error_sources import path


class StreamTests(unittest.TestCase):
    def setUp(self):
        self.origin = 1000 * NS
        self.stream = WindowStream(self.origin, self.origin - 100 * NS)

    def metric(self, second, value, name="bank.process.memory"):
        return {"timestamp_unix_ns": self.origin + int(second * NS), "start_unix_ns": self.origin - 200 * NS,
                "service": "bank-account", "instance": "one", "metric": name, "unit": "By", "semantics": "gauge",
                "temporality_raw": None, "monotonic": None, "scope_name": "bank", "scope_version": "1",
                "attributes_json": "{}", "distribution_json": None, "value_int": value, "value_float": None,
                "observed": True, "missing_reason": None}

    def account(self, request):
        return next(r for r in request["services"] if r["service"] == "bank-account")

    def http_trace(self, trace_id, source="bank-risk", gateway_status=503, gateway_second=4):
        rows = {}
        for (_, span_id), row in path(trace_id, source).items():
            second = gateway_second if span_id == "gateway" else 2
            rows[span_id] = {**row, "trace_id": trace_id, "span_id": span_id, "error_observed": True,
                             "start_unix_ns": self.origin + second * NS, "duration_ns": NS}
        rows["gateway"].update(status_raw=str(gateway_status), error_observed=gateway_status >= 400,
                               otel_status_raw="2" if gateway_status >= 500 else "0")
        return rows

    def test_future_events_cannot_change_current_features(self):
        self.stream.feed("metrics", self.metric(15, 99))
        self.stream.feed("metrics", self.metric(5, 1))
        self.assertEqual(1, self.account(self.stream.close(0))["features"]["memory_bytes"])
        self.assertEqual(99, self.account(self.stream.close(1))["features"]["memory_bytes"])

    def test_archived_warmup_is_available_before_first_close(self):
        self.stream.feed("metrics", self.metric(-55, 10))
        self.stream.close(0)
        self.assertEqual(0, self.stream.stats["late_records"])
        self.assertIn(("bank-account", -6), self.stream.bins.bins)

    def test_same_record_is_not_double_counted(self):
        self.stream.feed("metrics", self.metric(5, 10))
        self.stream.feed("metrics", self.metric(5, 10))
        row = self.account(self.stream.close(0))
        self.assertEqual(1, row["quality"]["counts"]["memory_bytes"])
        self.assertEqual(1, self.stream.stats["duplicates"])

    def test_conflicting_duplicate_invalidates_window(self):
        self.stream.feed("metrics", self.metric(5, 10))
        self.stream.feed("metrics", self.metric(5, 99))
        row = self.account(self.stream.close(0))
        self.assertTrue(all(v is None for v in row["features"].values()))
        self.assertEqual(1, row["quality"]["issues"]["observation_gap"])

    def test_late_data_is_reported_without_rewriting_previous_request(self):
        self.stream.feed("metrics", self.metric(5, 10))
        request = self.stream.close(0)
        unchanged = copy.deepcopy(request)
        self.stream.feed("metrics", self.metric(6, 99))
        self.assertEqual(unchanged, request)
        self.assertEqual(1, self.stream.stats["late_records"])
        self.assertIn(("bank-account", 0), self.stream.invalid)
        self.assertEqual("late_after_close", self.stream.notices[-1]["kind"])

    def test_window_close_order_and_grace_are_explicit(self):
        self.assertFalse(self.stream.ready(self.origin + 25 * NS - 1))
        self.assertTrue(self.stream.ready(self.origin + 25 * NS))
        with self.assertRaises(ValueError):
            self.stream.close(1)
        self.stream.close(0)
        with self.assertRaises(ValueError):
            self.stream.close(0)

    def test_long_stream_keeps_bounded_history(self):
        for wi in range(100):
            self.stream.feed("metrics", self.metric(wi * 10 + 5, wi))
            self.stream.close(wi)
        self.assertLessEqual(len(self.stream.bins.bins), 7)
        self.assertLessEqual(len(self.stream.seen), 8)
        self.assertLessEqual(len(self.stream.rates), 10)
        self.assertFalse(self.stream.pending)

    def test_buffer_limit_fails_instead_of_unbounded_growth(self):
        self.stream.max_pending = 1
        self.stream.feed("metrics", self.metric(5, 10))
        with self.assertRaisesRegex(ValueError, "buffer limit"):
            self.stream.feed("metrics", self.metric(6, 10))

    def test_no_ground_truth_fields_enter_api_payload(self):
        request = self.stream.close(0)
        self.assertEqual({"schema", "capture_start_unix_ns", "reference_start_unix_ns", "window_index", "services"}, set(request))
        self.assertTrue(all(r["features"]["trace_latency_p50_seconds"] is None for r in request["services"]))

    def test_http_counts_respect_server_scope_status_coverage_and_window_end(self):
        statuses = [200, 399, 400, 409, 499, 500, 599, 600, None]
        for index, status in enumerate(statuses):
            row = self.http_trace(str(index), gateway_status=status or 200, gateway_second=9)["gateway"]
            row.update(status_protocol="unspecified" if status is None else "http", status_raw=str(status))
            self.stream.feed("traces", row)
            self.stream.feed("traces", row)
        future = self.http_trace("future", gateway_status=503, gateway_second=10)["gateway"]
        self.stream.feed("traces", future)
        self.stream.feed("traces", {**future, "trace_id": "client", "kind": 3, "start_unix_ns": self.origin})
        self.stream.feed("traces", {**future, "trace_id": "other", "scope_name": "other", "start_unix_ns": self.origin})
        self.stream.close(0)
        self.assertEqual({"server_spans": 9, "known_status": 7, "client_errors": 3, "server_errors": 2},
                         self.stream.http_status_counts["bank-gateway"])
        self.assertEqual(0, self.stream.http_status_counts["bank-account"]["known_status"])
        self.stream.close(1)
        self.assertEqual({"server_spans": 1, "known_status": 1, "client_errors": 0, "server_errors": 1},
                         self.stream.http_status_counts["bank-gateway"])

    def test_http_counts_hide_both_sides_of_a_conflict_across_windows(self):
        row = self.http_trace("conflict", gateway_status=409)["gateway"]
        self.stream.feed("traces", row)
        self.stream.feed("traces", {**row, "service": "bank-risk", "start_unix_ns": self.origin + 11 * NS})
        payload = self.stream.close(0)
        first_counts = self.stream.http_status_counts
        self.assertIsNone(first_counts["bank-gateway"])
        self.assertEqual(1.0, next(r for r in payload["services"] if r["service"] == "bank-gateway")
                         ["features"]["trace_error_fraction"])
        self.stream.close(1)
        self.assertIsNone(self.stream.http_status_counts["bank-risk"])
        self.assertIsNone(first_counts["bank-gateway"])

    def test_http_evidence_preserves_missing_links_and_window_cutoff(self):
        stream = WindowStream(self.origin, self.origin - 60 * NS, retain_spans=True)
        for trace_id in range(5):
            for (_, span_id), row in path(trace_id, "bank-risk").items():
                offset = 4 if span_id == "gateway" else 2
                stream.feed("traces", {**row, "trace_id": trace_id, "span_id": span_id, "error_observed": True,
                                      "start_unix_ns": self.origin + offset * NS, "duration_ns": NS})
        for (_, span_id), row in path(5).items():
            offset = 24 if span_id == "receive" else 12
            stream.feed("traces", {**row, "trace_id": 5, "span_id": span_id, "error_observed": True,
                                  "start_unix_ns": self.origin + offset * NS, "duration_ns": NS})
        request = stream.close(0)
        self.assertNotIn("http_source", request)
        self.assertEqual({"bank-risk": 5}, stream.http_source_evidence()["support"])
        self.assertEqual("bank-risk", stream.http_source_evidence()["candidate"])
        stream.close(1)
        evidence = stream.http_source_evidence()
        self.assertIsNone(evidence["candidate"])
        self.assertEqual("unresolved_traces", evidence["status"])
        self.assertEqual({"unconfirmed_downstream": 1}, evidence["trace_outcomes"])
        for index in range(2, 10):
            stream.close(index)
        self.assertFalse(stream.closed_spans)

    def test_http_evidence_abstains_after_span_eviction(self):
        stream = WindowStream(self.origin, self.origin, max_pending=3, retain_spans=True)
        for index in range(3):
            for span_id in range(3):
                row = next(iter(path(index).values()))
                stream.feed("traces", {**row, "trace_id": index, "span_id": span_id, "error_observed": True,
                                      "start_unix_ns": self.origin + (10 * index + 1) * NS, "duration_ns": NS})
            stream.close(index)
        self.assertEqual(3, len(stream.closed_spans))
        self.assertEqual("trace_buffer_limit", stream.http_source_evidence()["status"])
        self.assertIsNone(stream.http_source_evidence()["candidate"])

    def test_transfer_503_requires_positive_local_response_evidence(self):
        for stage, expected in ((None, None), ("handler", None), ("before_handler", "bank-transfer")):
            with self.subTest(stage=stage):
                stream = WindowStream(self.origin, self.origin, retain_spans=True)
                for trace_id in range(5):
                    for (_, span_id), row in path(trace_id).items():
                        fields = {TRANSFER_RESPONSE_STAGE: stage} if span_id == "receive" and stage else {}
                        stream.feed("traces", {**row, **fields, "trace_id": trace_id, "span_id": span_id,
                                              "error_observed": True, "start_unix_ns": self.origin + NS, "duration_ns": NS})
                stream.close(0)
                evidence = stream.http_source_evidence()
                self.assertEqual(expected, evidence["candidate"])
                self.assertEqual("bank-transfer", stream.http_source_evidence(guard_transfer=False)["candidate"])
                if expected is None:
                    self.assertEqual("bank-transfer", evidence["visible_candidate"])
                    self.assertEqual({"transfer_origin_unverified": 5}, evidence["trace_outcomes"])

    def test_conflicting_span_cannot_supply_the_fifth_required_trace(self):
        stream = WindowStream(self.origin, self.origin, retain_spans=True)
        for trace_id in range(5):
            for row in self.http_trace(trace_id).values():
                stream.feed("traces", row)
        conflict = self.http_trace(0)["receive"]
        stream.feed("traces", {**conflict, "status_raw": "200", "error_observed": False})
        request = stream.close(0)

        risk = next(row for row in request["services"] if row["service"] == "bank-risk")
        self.assertEqual({"observation_gap": 1}, risk["quality"]["issues"])
        self.assertEqual("bank-risk", stream.http_source_evidence(exclude_conflicts=False)["candidate"])
        evidence = stream.http_source_evidence()
        self.assertEqual({"candidate": None, "status": "insufficient_support", "gateway_5xx_traces": 5,
                          "support": {"bank-risk": 4},
                          "trace_outcomes": {"confirmed": 4, "conflicting_duplicate": 1}}, evidence)

    def test_five_trusted_transfer_traces_confirm_despite_one_conflicting_trace(self):
        stream = WindowStream(self.origin, self.origin, retain_spans=True)
        for trace_id in range(6):
            rows = self.http_trace(trace_id, "bank-transfer")
            rows["receive"][TRANSFER_RESPONSE_STAGE] = "before_handler"
            for row in rows.values():
                stream.feed("traces", row)
            stream.feed("traces", rows["receive"])
        stream.feed("traces", {**self.http_trace(0, "bank-transfer")["receive"],
                              TRANSFER_RESPONSE_STAGE: "handler"})
        stream.close(0)

        self.assertEqual({"candidate": "bank-transfer", "status": "confirmed", "gateway_5xx_traces": 6,
                          "support": {"bank-transfer": 5},
                          "trace_outcomes": {"confirmed": 5, "conflicting_duplicate": 1}}, stream.http_source_evidence())

    def test_conflicting_gateway_codes_are_reported_in_either_arrival_order(self):
        for first, second in ((200, 503), (503, 200)):
            with self.subTest(first=first):
                stream = WindowStream(self.origin, self.origin, retain_spans=True)
                for row in self.http_trace(0, gateway_status=first).values():
                    stream.feed("traces", row)
                stream.feed("traces", self.http_trace(0, gateway_status=second)["gateway"])
                stream.close(0)

                self.assertEqual({"candidate": None, "status": "insufficient_support", "gateway_5xx_traces": 1,
                                  "support": {}, "trace_outcomes": {"conflicting_duplicate": 1}},
                                 stream.http_source_evidence())

    def test_late_conflict_does_not_rewrite_the_closed_http_decision(self):
        stream = WindowStream(self.origin, self.origin, retain_spans=True)
        for trace_id in range(5):
            for row in self.http_trace(trace_id).values():
                stream.feed("traces", row)
        for row in self.http_trace(5, gateway_second=14).values():
            stream.feed("traces", row)
        stream.close(0)
        previous = stream.http_source_evidence()
        self.assertEqual("bank-risk", previous["candidate"])

        for trace_id in (0, 5):
            row = self.http_trace(trace_id)["receive"]
            stream.feed("traces", {**row, "status_raw": "200", "error_observed": False})
        self.assertEqual(previous, stream.http_source_evidence())
        stream.close(1)
        self.assertEqual({"conflicting_duplicate": 1}, stream.http_source_evidence()["trace_outcomes"])
        for index in range(2, 10):
            stream.close(index)
        self.assertFalse(stream.trace_conflicts)
        self.assertFalse(stream.gateway_conflicts)


class TailTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="live-tail-", dir=REPO.parent / "tmp")
        self.root = Path(self.temp.name).resolve()
        self.assertTrue(self.root.is_relative_to((REPO.parent / "tmp").resolve()))
        self.path = self.root / "account.jsonl"

    def tearDown(self):
        self.temp.cleanup()

    def test_partial_lines_are_waited_for_and_read_once(self):
        tail = JsonlTail(self.root, from_end=False)
        self.path.write_bytes(b'{"a":')
        self.assertEqual([], tail.poll())
        with self.path.open("ab") as file:
            file.write(b'1}\n')
        self.assertEqual([{"a": 1}], tail.poll())
        self.assertEqual([], tail.poll())

    def test_startup_at_eof_does_not_replay_old_data_or_partial_record(self):
        self.path.write_bytes(b'{"old":1}\n{"partial":')
        tail = JsonlTail(self.root)
        with self.path.open("ab") as file:
            file.write(b'2}\n{"new":3}\n')
        self.assertEqual([{"new": 3}], tail.poll())

    def test_rotation_keeps_offset_on_renamed_file(self):
        self.path.write_text('{"old":1}\n', encoding="utf-8")
        tail = JsonlTail(self.root)
        self.path.rename(self.root / "account-old.jsonl")
        self.path.write_text('{"new":2}\n', encoding="utf-8")
        self.assertEqual([{"new": 2}], tail.poll())
        self.assertEqual([], tail.poll())

    def test_truncation_and_invalid_json_are_visible(self):
        self.path.write_text('{"old_record":12345}\n', encoding="utf-8")
        tail = JsonlTail(self.root)
        self.path.write_text('bad\n', encoding="utf-8")
        self.assertEqual([], tail.poll())
        self.assertEqual({"truncated_file", "invalid_json_line"}, {r["kind"] for r in tail.notices})
