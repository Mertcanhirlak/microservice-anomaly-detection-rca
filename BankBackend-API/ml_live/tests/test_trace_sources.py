import unittest
from unittest.mock import patch

from scripts import evaluate_trace_sources as ranker


def span(service, kind, start, end, parent=None):
    return {"service": service, "kind": kind, "start_unix_ns": start, "duration_ns": end - start,
            "scope_name": "server" if kind == 2 else "other", "operation": "request", "parent_span_id": parent}


class TraceSourceTests(unittest.TestCase):
    def test_overlapping_client_waits_are_subtracted_once_through_local_parent(self):
        spans = {("trace", "server"): span("bank-gateway", 2, 0, 100),
                 ("trace", "internal"): span("bank-gateway", 1, 5, 95, "server"),
                 ("trace", "call1"): span("bank-gateway", 3, 10, 70, "internal"),
                 ("trace", "call2"): span("bank-gateway", 3, 50, 90, "internal"),
                 ("trace", "callee"): span("bank-account", 2, 20, 65, "call1")}
        samples, edges = ranker.window_evidence(spans, 0, 100, "server")
        self.assertEqual(samples["bank-gateway", "request"], [(100, 20)])
        self.assertEqual(samples["bank-account", "request"], [(45, 45)])
        self.assertEqual(edges["bank-gateway", "bank-account"], 1)
        masked, masked_edges = ranker.window_evidence(spans, 0, 100, "server", "bank-account")
        self.assertEqual(masked["bank-gateway", "request"], [(100, 20)])
        self.assertFalse(masked_edges)

    def test_close_cannot_use_future_or_late_arrival(self):
        first, second = ranker.WIDTH, 2 * ranker.WIDTH
        def observation(identifier, end):
            return {**span("bank-account", 2, end - 1, end), "trace_id": "trace", "span_id": identifier}
        entries = [{"kind": "document", "signal": "traces", "document": [observation("now", first), observation("future", second)]},
                   {"kind": "close", "window_index": 0},
                   {"kind": "document", "signal": "traces", "document": [observation("late", first - 1)]},
                   {"kind": "close", "window_index": 1}]
        with patch.object(ranker, "lines", return_value=iter(entries)), patch.object(ranker, "records", side_effect=lambda document, _: document):
            a, b = list(ranker.closed_spans(ranker.REPO, 0, 2))
        self.assertEqual(set(a), {("trace", "now")})
        self.assertEqual(set(b), {("trace", "now"), ("trace", "future"), ("trace", "late")})

    def test_incomplete_and_tied_evidence_abstain(self):
        scores = {"bank-account": 3, "bank-transfer": 3}
        self.assertEqual(ranker.decision(scores, set(), set(scores))["status"], "tied")
        result = ranker.decision({"bank-account": 3}, {"bank-transfer"}, {"bank-account"})
        self.assertEqual(result["status"], "incomplete")
        self.assertIsNone(result["candidate"])
