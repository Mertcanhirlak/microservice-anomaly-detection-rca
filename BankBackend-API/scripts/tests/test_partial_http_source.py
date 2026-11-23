from collections import Counter
import unittest
from unittest.mock import patch

from scripts import evaluate_partial_http_source as diagnostic


class PartialHTTPSourceTests(unittest.TestCase):
    def test_requires_minimum_linked_support_and_only_known_handler_residual(self):
        known = diagnostic.UNPROVEN_HANDLER
        self.assertEqual("bank-risk", diagnostic.partial_candidate({"bank-risk": 8}, Counter(confirmed=8, **{known: 2}), 10))
        self.assertIsNone(diagnostic.partial_candidate({"bank-risk": 7}, Counter(confirmed=7, **{known: 2}), 9))
        self.assertIsNone(diagnostic.partial_candidate({"bank-risk": 4}, Counter(confirmed=4, **{known: 1}), 5))
        self.assertIsNone(diagnostic.partial_candidate({"bank-risk": 8}, Counter(confirmed=8, transfer_stage_missing_or_ambiguous=2), 10))

    def test_explicitly_confirmed_conflict_blocks_even_high_support(self):
        known = diagnostic.UNPROVEN_HANDLER
        self.assertIsNone(diagnostic.partial_candidate({"bank-account": 9, "bank-transfer": 1},
                                                        Counter(confirmed=10, **{known: 1}), 11))
        self.assertIsNone(diagnostic.partial_candidate({"bank-transfer": 9}, Counter(confirmed=9, **{known: 1}), 10))

    def test_transfer_stage_distinguishes_explicit_origin_from_unresolved_handler(self):
        def server(name, stage=None):
            return {"service": name, "kind": 2, "scope_name": "http", "status_protocol": "http", "status_raw": "503",
                    diagnostic.TRANSFER_RESPONSE_STAGE: stage}

        for stage, expected in (("before_handler", ("bank-transfer", "confirmed")),
                                ("handler", (None, diagnostic.UNPROVEN_HANDLER)),
                                (None, (None, "transfer_stage_missing_or_ambiguous"))):
            spans = {"gateway": server("bank-gateway"), "transfer": server("bank-transfer", stage)}
            with self.subTest(stage=stage), patch.object(diagnostic, "trace_origin", return_value=("bank-transfer", "confirmed")):
                self.assertEqual(expected, diagnostic.trace_evidence(spans, ["gateway"], "http"))

    def test_existing_confirmed_result_is_preserved(self):
        baseline = {"candidate": "bank-transfer", "status": "confirmed", "gateway_5xx_traces": 5}
        with patch.object(diagnostic, "guarded_http_evidence", return_value=baseline):
            self.assertEqual({"guarded": "bank-transfer", "guarded_status": "confirmed", "partial": "bank-transfer",
                              "partial_status": "confirmed", "gateway_5xx_traces": 5}, diagnostic.compare_window({}, 0, 1, "http"))
