import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT.parent / "tmp/research_runtime"))
from ml_data.features import check_partitions, feature_unit, training_end
from ml_data.windowing import EventBins, NS, counter_delta, histogram_quantile, session_windows

POLICY = json.loads((ROOT / "ml_data/feature_policy.json").read_text())


def metric(time, value, name="bank.process.cpu.time", instance="i", **changes):
    row = {"timestamp_unix_ns": int(time*NS), "start_unix_ns": 0, "service": "bank-account", "instance": instance,
        "metric": name, "unit": "s", "scope_name": "Bank.Service", "scope_version": "1.1.0", "attributes_json": "{}",
        "semantics": "sum", "temporality_raw": "2", "monotonic": True, "observed": True,
        "value_float": float(value) if value is not None else None, "value_int": None, "distribution_json": None}
    row.update(changes)
    return row


def span(start, duration, kind=2, error=False):
    return {"start_unix_ns": int(start*NS), "duration_ns": int(duration*NS), "service": "bank-account", "instance": "i", "kind": kind, "error_observed": error, "scope_name": "Microsoft.AspNetCore"}


class WindowingTests(unittest.TestCase):
    def test_first_cumulative_value_is_not_an_interval_delta(self):
        self.assertEqual((None, "first_observation"), counter_delta(None, (5*NS, 99999), 12*NS))

    def test_reset_gap_and_duplicate_time_do_not_create_rates(self):
        for prior, now, expected in (((0, 100), (NS, 2), "counter_reset"), ((0, 1), (13*NS, 2), "observation_gap"),
            ((NS, 1), (NS, 2), "non_increasing_time")):
            self.assertEqual((None, expected), counter_delta(prior, now, 12*NS))

    def test_integer_window_boundary_preserves_nanosecond_precision(self):
        origin = 1793120000123456789
        bins = EventBins(origin, "bank", POLICY)
        self.assertEqual(0, bins.index(origin+10*NS))
        self.assertEqual(1, bins.index(origin+10*NS+1))

    def test_future_metrics_do_not_change_past_features(self):
        rows = [metric(0, 0), metric(5, 5), metric(10, 10)]
        first, changed = EventBins(0, "bank", POLICY), EventBins(0, "bank", POLICY)
        for row in rows:
            first.metric(row)
            changed.metric(row)
        changed.metric(metric(15, 1000000))
        self.assertEqual(first.summarize("bank-account", 0), changed.summarize("bank-account", 0))

    def test_unfinished_span_is_only_visible_after_it_closes(self):
        bins = EventBins(0, "bank", POLICY)
        bins.span(span(1, 30))
        self.assertIsNone(bins.summarize("bank-account", 0)[0].get("trace_latency_p50_seconds"))
        self.assertEqual(30, bins.summarize("bank-account", 3)[0]["trace_latency_p50_seconds"])

    def test_non_server_spans_are_not_counted_as_bank_requests(self):
        bins = EventBins(0, "bank", POLICY)
        bins.span(span(1, .1, kind=3))
        self.assertIsNone(bins.summarize("bank-account", 0)[0]["trace_server_rate"])

    def test_proxy_server_span_is_not_a_second_inbound_request(self):
        bins = EventBins(0, "bank", POLICY)
        inbound = span(1, .1)
        proxy = {**span(1, .09, error=None), "scope_name": "Yarp.ReverseProxy"}
        bins.span(inbound)
        bins.span(proxy)
        values, quality = bins.summarize("bank-account", 0)
        self.assertEqual(.1, values["trace_server_rate"])
        self.assertEqual(1, values["trace_status_coverage"])
        self.assertEqual(1, quality["counts"]["trace_latency_p50_seconds"])

    def test_unknown_kind_and_protocol_never_imply_rca_http_errors_or_rps(self):
        bins = EventBins(0, "rcaeval", POLICY)
        bins.span(span(1, .1, kind=None, error=None))
        values, _ = bins.summarize("bank-account", 0)
        self.assertNotIn("trace_server_rate", values)
        self.assertNotIn("trace_error_fraction", values)
        self.assertEqual(.1, values["untyped_span_latency_p50_seconds"])

    def test_empty_native_metric_is_not_zero(self):
        bins = EventBins(0, "rcaeval", POLICY)
        bins.metric(metric(5, None, name="cpu", observed=False))
        values, data = bins.summarize("bank-account", 0)
        self.assertIsNone(values.get("native.cpu"))
        self.assertEqual(1, data["issues"]["explicit_missing_native"])
        self.assertIsNone(feature_unit("native.cpu"))

    def test_scope_or_instance_changes_never_pair_cumulative_counters(self):
        bins = EventBins(0, "bank", POLICY)
        bins.metric(metric(1, 100, instance="a"))
        bins.metric(metric(6, 1000, instance="b"))
        self.assertIsNone(bins.summarize("bank-account", 0)[0].get("cpu_cores"))

    def test_histogram_quantile_uses_bucket_deltas_not_cumulative_totals(self):
        bins = EventBins(0, "bank", POLICY)
        for timestamp, counts in ((1, [5, 5, 0]), (6, [6, 14, 0])):
            histogram = {"explicitBounds": [.1, 1.], "bucketCounts": counts, "count": sum(counts)}
            bins.metric(metric(timestamp, None, name="bank.request.duration", monotonic=None,
                distribution_json=json.dumps(histogram)))
        self.assertAlmostEqual(.95, bins.summarize("bank-account", 0)[0]["histogram_latency_p95_seconds"])

    def test_low_count_and_infinite_histogram_bucket_have_no_p95(self):
        self.assertIsNone(histogram_quantile([.1, 1.], [1, 1, 0], .95, 5))
        self.assertIsNone(histogram_quantile([.1, 1.], [0, 0, 10], .95, 5))

    def test_previous_sixty_seconds_excludes_current_cpu_spike(self):
        bins = EventBins(60*NS, "bank", POLICY)
        for time in range(0, 71, 5):
            value = time if time <= 60 else 60+(time-60)*1000
            bins.metric(metric(time, value))
        info = {"session_id": "s", "source": "bank", "start_unix_ns": 60*NS, "end_unix_ns": 70*NS}
        window = list(session_windows(info, bins, ["bank-account"], 0, POLICY))[0]
        self.assertEqual(1000, window["values"]["cpu_cores"])
        self.assertEqual(1, window["values"]["history_cpu_cores"])
        self.assertLessEqual(window["quality"]["last"]["history_cpu_cores"], window["window_start_unix_ns"])

    def test_labels_and_fault_configuration_cannot_change_numeric_features(self):
        bins = EventBins(0, "bank", POLICY)
        bins.span(span(1, .1))
        info = {"session_id": "s", "source": "bank", "start_unix_ns": 0, "end_unix_ns": 10*NS}
        first = list(session_windows(info, bins, ["bank-account"], 0, POLICY))[0]["values"]
        info.update(root_service="bank-risk", fault="cpu", inject_start_unix_ns=4*NS)
        changed = list(session_windows(info, bins, ["bank-account"], 0, POLICY))[0]["values"]
        self.assertEqual(first, changed)

    def test_overlapping_training_and_test_sessions_are_rejected(self):
        base = {"dataset": "Bank", "start_unix_ns": 0, "end_unix_ns": 20*NS}
        sessions = [{**base, "session_id": "a", "split_group": "a", "role": "train_candidate"},
            {**base, "session_id": "b", "split_group": "b", "role": "test", "start_unix_ns": 10*NS}]
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            check_partitions(sessions)

    def test_split_group_cannot_cross_roles_even_without_time_overlap(self):
        sessions = [{"dataset": "Bank", "session_id": "a", "split_group": "g", "role": "train", "start_unix_ns": 0, "end_unix_ns": NS},
            {"dataset": "Bank", "session_id": "b", "split_group": "g", "role": "test", "start_unix_ns": 2*NS, "end_unix_ns": 3*NS}]
        with self.assertRaisesRegex(ValueError, "split group"):
            check_partitions(sessions)

    def test_held_out_sessions_and_faulted_bank_sessions_cannot_build_training_graph(self):
        base = {"source": "bank", "role": "test", "end_unix_ns": 100}
        self.assertIsNone(training_end(base, {"healthy_control": True}))
        base["role"] = "train_candidate"
        with self.assertRaisesRegex(ValueError, "healthy training"):
            training_end(base, {"healthy_control": False})

    def test_request_rates_add_across_routes_not_across_counter_generations(self):
        bins = EventBins(0, "bank", POLICY)
        for route, difference in (("GET", 10), ("POST", 5)):
            attrs = json.dumps({"route": route})
            bins.metric(metric(0, 100, name="bank.requests", unit="{request}", attributes_json=attrs))
            bins.metric(metric(5, 100+difference, name="bank.requests", unit="{request}", attributes_json=attrs))
        self.assertEqual(3, bins.summarize("bank-account", 0)[0]["request_rate"])

    def test_repeated_summaries_are_pure_and_do_not_mutate_quality(self):
        bins = EventBins(0, "bank", POLICY)
        bins.metric(metric(0, 0))
        bins.metric(metric(5, 5))
        self.assertEqual(bins.summarize("bank-account", 0), bins.summarize("bank-account", 0))


if __name__ == "__main__":
    unittest.main()
