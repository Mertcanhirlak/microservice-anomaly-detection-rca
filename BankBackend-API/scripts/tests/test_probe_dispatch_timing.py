from unittest import TestCase

from scripts.probe_dispatch_timing import LIMIT_NS, MAX_WORKERS, compare_clock, dispatch_allowed, timing


class DispatchTimingTests(TestCase):
    def test_intervals_sum_to_worker_start_delay(self):
        row = timing(1_000, 2_500, 7_800)
        self.assertEqual((1_500, 5_300, 6_800),
                         (row["before_enqueue_ns"], row["worker_wait_ns"], row["total_dispatch_ns"]))

    def test_reversed_clock_order_fails(self):
        with self.assertRaisesRegex(ValueError, "clock ordering"):
            timing(10, 9, 11)
        with self.assertRaisesRegex(ValueError, "clock ordering"):
            timing(10, 12, 11)

    def test_admission_distinguishes_lateness_and_worker_saturation(self):
        self.assertEqual((True, None), dispatch_allowed(LIMIT_NS, 0, MAX_WORKERS - 1, MAX_WORKERS, LIMIT_NS))
        self.assertEqual(["dispatch_lag", "in_flight_limit"], compare_clock()["checked_drop_reasons"])
