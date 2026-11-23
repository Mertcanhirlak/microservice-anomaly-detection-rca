import unittest
from collections import Counter

from scripts import evaluate_window_trace_loss as evaluate
from scripts import window_trace_loss as loss
from scripts.evaluate_http_error_sources import HTTP_CLIENT_SCOPE, window_evidence
from ml_live.http_source import guarded_http_evidence, TRANSFER_RESPONSE_STAGE
from ml_live.tests.test_http_error_sources import path, span as chain_span


SCOPE = "Microsoft.AspNetCore"


def span(service, *, kind=2, start=2, duration=2, code=200, parent=None, scope=SCOPE):
    return {"service": service, "kind": kind, "start_unix_ns": start, "duration_ns": duration,
            "status_raw": str(code), "status_protocol": "http" if code is not None else "unspecified",
            "scope_name": scope, "parent_span_id": parent}


def server_samples(service, codes):
    return {(service, str(index)): span(service, code=code) for index, code in enumerate(codes)}


class WindowTraceLossTests(unittest.TestCase):
    def test_rate_counts_valid_servers_at_completion_and_uses_4xx_in_the_denominator(self):
        rows = server_samples("bank-risk", [503, 401, 200, 200, 200, 600, None])
        rows.update({
            ("window", "at-start"): span("bank-risk", start=-2, duration=2, code=500),
            ("window", "at-end"): span("bank-risk", start=9, duration=1, code=503),
            ("window", "after-end"): span("bank-risk", start=9, duration=2, code=503),
            ("window", "client"): span("bank-risk", kind=3, code=503, scope=HTTP_CLIENT_SCOPE),
            ("window", "other"): span("bank-risk", code=503, scope="custom"),
        })
        result = loss.http_5xx_rate(rows, 0, 10, SCOPE)
        self.assertEqual("bank-risk", result["candidate"])
        self.assertEqual({"server_spans": 8, "known_http": 6, "server_errors": 2, "rate": 2 / 6},
                         result["services"]["bank-risk"])

    def test_equal_fractions_abstain_and_low_support_does_not_break_a_tie(self):
        rows = {**server_samples("bank-account", [503] * 2 + [200] * 8),
                **server_samples("bank-risk", [503] + [200] * 4),
                **server_samples("bank-transfer", [503] * 4)}
        result = loss.http_5xx_rate(rows, 0, 10, SCOPE)
        self.assertIsNone(result["candidate"])
        self.assertEqual("tied", result["status"])
        self.assertEqual(["bank-account", "bank-risk"], result["top"])

    def test_no_data_and_no_error_have_different_reasons(self):
        self.assertEqual("insufficient_observations", loss.http_5xx_rate({}, 0, 10, SCOPE)["status"])
        normal = server_samples("bank-gateway", [200] * 5)
        self.assertEqual("no_5xx", loss.http_5xx_rate(normal, 0, 10, SCOPE)["status"])

    def test_pairs_require_both_ends_in_the_window_and_an_unambiguous_direct_server(self):
        rows = {
            ("one", "client"): span("bank-transfer", kind=3, scope=HTTP_CLIENT_SCOPE),
            ("one", "server"): span("bank-risk", parent="client", code=503),
            ("two", "client"): span("bank-transfer", kind=3, start=9, duration=2, scope=HTTP_CLIENT_SCOPE),
            ("two", "server"): span("bank-risk", start=9, duration=1, parent="client"),
            ("three", "client"): span("bank-transfer", kind=3, scope=HTTP_CLIENT_SCOPE),
            ("three", "server"): span("bank-risk", parent="client"),
            ("three", "other-server"): span("bank-customer", parent="client"),
            ("four", "server"): span("bank-risk", parent="missing"),
            ("five", "client"): span("bank-transfer", kind=3, scope="custom"),
            ("five", "server"): span("bank-account", parent="client"),
            ("six", "client"): span("bank-transfer", kind=3, start=1, scope=HTTP_CLIENT_SCOPE, code=200),
            ("six", "server"): span("bank-account", parent="client", code=200),
        }
        calls = loss.matching_calls(rows, 0, 10, SCOPE)
        self.assertEqual([("six", "client"), ("one", "client")], [call.client for call in calls])

    def test_masks_remove_identical_budgets_and_target_quotas_for_every_seed(self):
        calls = [loss.TransferCall((str(i), "client"), (str(i), "server"), ("account", "risk", "customer")[i % 3], i, i + 1)
                 for i in range(117)]
        status, size, masks = loss.paired_masks(calls)
        self.assertEqual(("ready", 23, 10), (status, size, len(masks)))
        self.assertEqual((status, size, masks), loss.paired_masks(calls))
        for _, offset, contiguous, random in masks:
            self.assertEqual(calls[offset:offset + size], contiguous)
            self.assertEqual(46, len(loss.dropped_spans(contiguous)))
            self.assertEqual(46, len(loss.dropped_spans(random)))
            self.assertEqual(Counter(c.target for c in contiguous), Counter(c.target for c in random))
        self.assertGreater(len({frozenset(loss.dropped_spans(random)) for _, _, _, random in masks}), 1)

    def test_small_and_unexchangeable_pools_are_unavailable(self):
        self.assertEqual(("insufficient_pairs", 0, []), loss.paired_masks([]))
        calls = [loss.TransferCall((str(i), "client"), (str(i), "server"), str(i), i, i + 1) for i in range(10)]
        self.assertEqual(("no_alternative_blocks", 2, []), loss.paired_masks(calls))

    def test_unalarmed_events_stay_in_the_unmasked_denominator(self):
        event = {"target": "bank-risk", "window_index": None, "mask_status": "no_full_application_alarm",
                 "paired_masks": [], "healthy_windows": 4, "healthy_5xx_candidates": 0}
        summary = evaluate.summarize([event], [])
        self.assertEqual(1, summary["no_full_alarm"])
        self.assertEqual(1, summary["outcomes"]["complete"]["http_chain"]["abstained"])
        self.assertEqual(0, summary["outcomes"]["random"]["http_chain"]["abstained"])

    def test_losing_both_ends_can_make_the_original_chain_select_transfer(self):
        rows = {}
        for index in range(5):
            trace = str(index)
            rows.update(path(trace))
            rows[trace, "receive"][TRANSFER_RESPONSE_STAGE] = "handler"
            rows[trace, "account-send"] = chain_span("bank-transfer", 3, HTTP_CLIENT_SCOPE, "receive", 503)
            rows[trace, "account"] = chain_span("bank-account", 2, SCOPE, "account-send", 503)
        calls = loss.matching_calls(rows, 0, 10, SCOPE)
        self.assertEqual(5, len(calls))
        self.assertEqual("bank-account", window_evidence(rows, 0, 10, SCOPE)["candidate"])
        left = {call.client for call in calls}
        right = {call.server for call in calls}
        for removed in (left, right):
            view = {key: row for key, row in rows.items() if key not in removed}
            self.assertIsNone(window_evidence(view, 0, 10, SCOPE)["candidate"])
        masked = {key: row for key, row in rows.items() if key not in loss.dropped_spans(calls)}
        self.assertEqual("bank-transfer", window_evidence(masked, 0, 10, SCOPE)["candidate"])
        self.assertIsNone(guarded_http_evidence(masked, 0, 10, SCOPE)["candidate"])
