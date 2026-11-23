import unittest

from scripts import evaluate_http_error_sources as errors


SERVER = "Microsoft.AspNetCore"


def span(service, kind, scope, parent, status):
    return {"service": service, "kind": kind, "scope_name": scope, "parent_span_id": parent,
            "status_protocol": "http" if status else "unspecified", "status_raw": str(status) if status else "null",
            "otel_status_raw": "2" if status and status >= 500 else "0", "start_unix_ns": 1, "duration_ns": 3}


def path(trace_id, origin="bank-transfer"):
    return {(trace_id, "gateway"): span("bank-gateway", 2, SERVER, "external", 503),
            (trace_id, "proxy"): span("bank-gateway", 2, "Yarp.ReverseProxy", "gateway", None),
            (trace_id, "send"): span("bank-gateway", 3, errors.HTTP_CLIENT_SCOPE, "proxy", 503),
            (trace_id, "receive"): span(origin, 2, SERVER, "send", 503)}


class HttpErrorSourceTests(unittest.TestCase):
    def test_matching_http_hop_finds_terminal_service_without_unrelated_traces(self):
        spans = {key: row for n in range(5) for key, row in path(n).items()}
        result = errors.window_evidence(spans, 0, 10, SERVER)
        self.assertEqual("bank-transfer", result["candidate"])
        self.assertEqual({"bank-transfer": 5}, result["support"])
        self.assertEqual("no_gateway_5xx", errors.window_evidence(spans, 4, 10, SERVER)["status"])

    def test_missing_hop_abstains_with_or_without_the_downstream_server(self):
        spans = {key: row for n in range(5) for key, row in path(n).items()}
        for mode, reason in (("missing_transfer_server", "unconfirmed_downstream"), ("missing_gateway_client", "missing_parent")):
            result = errors.window_evidence(spans, 0, 10, SERVER, errors.MASKS[mode])
            self.assertIsNone(result["candidate"])
            self.assertEqual({reason: 5}, result["trace_outcomes"])
        only_gateway = {key: row for key, row in spans.items() if key[1] in ("gateway", "proxy")}
        self.assertEqual({"no_cross_service_confirmation": 5},
                         errors.window_evidence(only_gateway, 0, 10, SERVER)["trace_outcomes"])

    def test_transport_error_after_an_observed_hop_blocks_attribution(self):
        spans = path(0)
        spans[(0, "timeout")] = span("bank-transfer", 3, errors.HTTP_CLIENT_SCOPE, "receive", None)
        self.assertEqual({"ambiguous_downstream": 1}, errors.window_evidence(spans, 0, 10, SERVER)["trace_outcomes"])

    def test_two_hop_503_distinguishes_relay_from_source(self):
        spans = path(0)
        spans[(0, "account-send")] = span("bank-transfer", 3, errors.HTTP_CLIENT_SCOPE, "receive", 503)
        spans[(0, "account")] = span("bank-account", 2, SERVER, "account-send", 503)
        spans[(0, "risk-send")] = span("bank-transfer", 3, errors.HTTP_CLIENT_SCOPE, "receive", 200)
        spans[(0, "risk")] = span("bank-risk", 2, SERVER, "risk-send", 200)
        tree = {sid: row for (_, sid), row in spans.items()}
        self.assertEqual(("bank-account", "confirmed"), errors.trace_origin(tree, "gateway", SERVER))
        tree["account-send"]["status_raw"] = "500"
        tree["account"]["status_raw"] = "500"
        self.assertEqual((None, "ambiguous_downstream"), errors.trace_origin(tree, "gateway", SERVER))

    def test_disagreement_and_low_support_both_abstain(self):
        single = errors.window_evidence(path(0), 0, 10, SERVER)
        self.assertEqual("insufficient_support", single["status"])
        spans = {key: row for n in range(5) for key, row in path(n).items()}
        spans.update(path(5, "bank-account"))
        mixed = errors.window_evidence(spans, 0, 10, SERVER)
        self.assertEqual("conflicting_origins", mixed["status"])
        self.assertIsNone(mixed["candidate"])
