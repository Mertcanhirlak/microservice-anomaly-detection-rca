import unittest
from unittest.mock import Mock, patch
from urllib.error import URLError

from scripts import jaeger_acceptance


def snapshot(*, missing_parent=False, duration=1_500_000, gateway_parent=None):
    def span(identifier, service, parent=None, kind="server"):
        return {
            "spanID": identifier,
            "processID": service,
            "duration": duration if service == "bank-account" else 1,
            "tags": [{"key": "span.kind", "value": kind}],
            "references": [{"refType": "CHILD_OF", "traceID": "trace", "spanID": parent}] if parent else [],
        }

    spans = [
        span("gateway", "bank-gateway", gateway_parent),
        span("transfer", "bank-transfer", "gateway"),
        span("customer", "bank-customer", "transfer"),
        span("risk", "bank-risk", "transfer"),
        span("account", "bank-account", "transfer-client"),
    ]
    if not missing_parent:
        spans.append(span("transfer-client", "bank-transfer", "transfer", kind="client"))
    return {"data": [{"traceID": "trace", "spans": spans,
                      "processes": {service: {"serviceName": service} for service in jaeger_acceptance.SERVICES}}]}


class JaegerAcceptanceTests(unittest.TestCase):
    def poll(self, snapshots, *, timeout_seconds=30, minimum_account_seconds=0):
        seconds = 0

        def sleep(interval):
            nonlocal seconds
            seconds += interval

        reader = Mock(side_effect=snapshots)
        with (patch.object(jaeger_acceptance.time, "monotonic", side_effect=lambda: seconds),
              patch.object(jaeger_acceptance.time, "sleep", side_effect=sleep)):
            result = jaeger_acceptance.wait_for_trace(reader, minimum_account_seconds, timeout_seconds=timeout_seconds)
        return result, reader

    def test_waits_for_missing_parent_even_with_all_five_services(self):
        partial, complete = snapshot(missing_parent=True), snapshot()
        self.assertTrue(jaeger_acceptance.evaluate_trace(partial, 0)[0][1])
        (document, checks, count), _ = self.poll([{"data": []}, partial, complete])
        self.assertIs(document, complete)
        self.assertEqual(3, count)
        self.assertTrue(all(passed for _, passed, _ in checks))

    def test_deadline_keeps_latest_available_snapshot_and_failed_parent(self):
        partial = snapshot(missing_parent=True)
        (document, checks, count), reader = self.poll([partial, {"data": []}], timeout_seconds=2)
        self.assertIs(document, partial)
        self.assertEqual(2, count)
        self.assertEqual([2, 1], [call.args[0] for call in reader.call_args_list])
        self.assertEqual(("cross-service ancestry", False, {
            "services_from_account": ["bank-account"], "missing_parent": "transfer-client",
        }), checks[-1])

    def test_waits_for_minimum_account_duration_when_required(self):
        short, delayed = snapshot(duration=800_000), snapshot()
        (document, checks, count), _ = self.poll([short, delayed], minimum_account_seconds=1.3)
        self.assertIs(document, delayed)
        self.assertEqual(2, count)
        self.assertEqual(("account delay in trace", True, {"account_duration_microseconds": 1_500_000}), checks[-1])

    def test_rejects_cycle_even_when_all_ancestry_services_are_visible(self):
        checks = jaeger_acceptance.evaluate_trace(snapshot(gateway_parent="account"), 0)
        self.assertEqual(("cross-service ancestry", False, {
            "services_from_account": jaeger_acceptance.EXPECTED_PATH, "cycle_span": "account",
        }), checks[-1])

    def test_transient_query_timeouts_can_recover(self):
        complete = snapshot()
        (document, checks, count), _ = self.poll([TimeoutError(), URLError(TimeoutError()), complete])
        self.assertIs(document, complete)
        self.assertEqual(3, count)
        self.assertTrue(all(passed for _, passed, _ in checks))
