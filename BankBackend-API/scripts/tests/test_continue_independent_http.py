from pathlib import Path
import unittest
from unittest.mock import patch

from scripts import continue_independent_http as continuation


class DispatchLossTests(unittest.TestCase):
    def setUp(self):
        self.run = Path("capture")
        self.drop = {"outcome": "generator_drop", "reason": "dispatch_lag", "seq": 883,
                     "offset_ns": -2237306308, "dispatch_lag_ns": 324323308}
        self.audit = {
            "passed": False,
            "application_fault": {"errors": ["unexpected_http_or_request_timing"], "generator_drops": 1,
                                  "invalid_request_sequences": [883]},
            "base": {"integrity_passed": True, "quality_passed": True},
            "counter": {"passed": True, "usable_windows": dict.fromkeys(continuation.live.SERVICES, 21)},
            "replay": {"passed": True, "http_source_windows_matched": 21, "statistics": {}},
            "issues": [], "live_status": "completed_session", "delivery_lag_seconds": {"max": 15.391},
        }
        self.acceptance = {"window_count_per_session": 21, "minimum_counter_window_fraction": .95,
                           "max_wall_monotonic_drift_seconds": .5, "max_delivery_lag_seconds": 25}

    def dispatch_losses(self):
        documents = {"status.json": {"epoch": 1}, "manifest.json": {"clock_elapsed_difference_ns": 648100}}
        with patch.object(continuation.live, "lines", return_value=[self.drop]), \
             patch.object(continuation.live, "read", side_effect=lambda path: documents[path.name]):
            return continuation.dispatch_losses(self.run, self.audit, self.acceptance)

    def test_dispatch_loss_with_clean_remaining_audits(self):
        self.assertEqual([{"seq": 883, "offset_ns": -2237306308, "dispatch_lag_ns": 324323308}], self.dispatch_losses())

    def test_additional_bad_request_blocks_replacement(self):
        self.audit["application_fault"]["invalid_request_sequences"].append(884)
        with self.assertRaisesRegex(ValueError, "only dispatch-lag drops"):
            self.dispatch_losses()

    def test_in_flight_drop_does_not_use_dispatch_continuation(self):
        self.drop["reason"] = "in_flight_limit"
        with self.assertRaisesRegex(ValueError, "only dispatch-lag drops"):
            self.dispatch_losses()
