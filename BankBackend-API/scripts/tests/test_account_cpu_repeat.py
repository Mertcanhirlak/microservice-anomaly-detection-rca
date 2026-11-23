from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from scripts import continue_account_cpu_repeat as continuation
from scripts import evaluate_account_cpu_repeat as account


class AccountCpuRepeatTests(TestCase):
    def test_candidate_only_changes_decided_windows_after_the_first_minute(self):
        row = {"context": account.CONTEXT, "persistent_score": 0.03, "threshold": 0.16, "alarm": False}
        self.assertEqual({"frozen_account_pressure": False, "candidate_account_pressure": True},
                         account.account_decisions(row, 0.0))
        for values, expected in (({"persistent_score": 0.0}, False),
                                 ({"persistent_score": None, "alarm": None}, None),
                                 ({"context": "first_minute"}, False)):
            self.assertIs(account.account_decisions({**row, **values}, 0.0)["candidate_account_pressure"], expected)

    def test_counter_delta_uses_only_complete_samples_from_the_matched_interval(self):
        def sample(read, observed, periods, throttled, service=account.TARGET):
            return {"service": service, "container": "container", "read_started_unix_ns": read * 10**9,
                    "observed_unix_ns": observed * 10**9, "counters": {"periods": periods, "throttled_periods": throttled}}

        archived = {"run": "local", "windows": [{"end_unix_ns": account.WIDTH}]}
        samples = [sample(69, 71, 98, 7), sample(71, 72, 100, 8), sample(75, 76, 300, 100, "bank-risk"),
                   sample(78, 79, 170, 22), sample(79, 80, 180, 30)]
        with patch.object(account.live, "lines", return_value=iter(samples)):
            result = account.counter_delta(archived, [7])
        self.assertEqual(2, result["sample_count"])
        self.assertEqual(70, result["periods"])
        self.assertEqual(14, result["throttled_periods"])
        self.assertEqual(.2, result["throttled_fraction"])

    def test_pair_replacement_requires_timeout_started_inside_confirmed_quota(self):
        observation = {"active": {"observed_unix_ns": 100}, "release_started_unix_ns": 200}
        good = {"passed": True}
        audit = {"passed": False, "cpu": {"invalid_sequences": [7], "errors": ["unexpected_request_or_response"]},
                 "base": {"integrity_passed": True, "quality_passed": True}, "counter": good,
                 "replay": good, "issues": [], "live_status": "completed_session"}
        row = {"seq": 7, "started_unix_ns": 120, "offset_ns": 90, "latency_ns": 60, "outcome": "transport_error",
               "error_type": "TimeoutError", "http_status": None}
        with patch.object(continuation.live, "read", return_value=observation):
            with patch.object(continuation.live, "lines", return_value=[row]):
                self.assertEqual([{"seq": 7, "offset_ns": 90, "latency_ns": 60, "error_type": "TimeoutError"}],
                                 continuation.transport_timeouts(Path("archive"), audit))
            with patch.object(continuation.live, "lines", return_value=[{**row, "started_unix_ns": 200}]):
                with self.assertRaisesRegex(ValueError, "timeouts inside the confirmed dose"):
                    continuation.transport_timeouts(Path("archive"), audit)
