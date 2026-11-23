import copy
from collections import Counter
from datetime import date
from http.client import IncompleteRead
from pathlib import Path
import unittest
from unittest.mock import patch

from experiments import cpu_counter_pilot, cpu_quota, cpu_study, healthy_quota, capacity_check
from experiments.protocol import build_plan, digest
from ml_models import cpu_study_evaluation as scoring


class CpuStudyTests(unittest.TestCase):
    def test_docker_counter_get_retries_truncated_responses_without_hiding_invalid_data(self):
        complete = {"cpu_stats": {}}
        with (patch.object(cpu_quota, "docker_read", side_effect=[IncompleteRead(b""), complete]) as read,
              patch.object(cpu_quota.time, "sleep") as delay):
            self.assertIs(cpu_quota.docker_get("/stats"), complete)
            self.assertEqual(read.call_count, 2)
            delay.assert_called_once_with(.04)
        with (patch.object(cpu_quota, "docker_read", side_effect=IncompleteRead(b"")) as read,
              patch.object(cpu_quota.time, "sleep")):
            with self.assertRaises(IncompleteRead):
                cpu_quota.docker_get("/stats")
            self.assertEqual(read.call_count, 4)
        with patch.object(cpu_quota, "docker_read", side_effect=ValueError("invalid payload")) as read:
            with self.assertRaisesRegex(ValueError, "invalid payload"):
                cpu_quota.docker_get("/stats")
            read.assert_called_once()

    def setUp(self):
        self.spec = cpu_study.read(cpu_study.SPEC)

    def test_four_cases_have_four_pairs_and_reversed_order(self):
        rows = cpu_study.design(self.spec, 42)
        self.assertEqual(32, len(rows))
        directions = {}
        for a, b in zip(rows[::2], rows[1::2]):
            self.assertEqual(a["pair_id"], b["pair_id"])
            self.assertEqual({"control", "treatment"}, {a["condition"], b["condition"]})
            configs = [cpu_study.config_for(self.spec, r, "study") for r in (a, b)]
            self.assertEqual(digest(build_plan(configs[0])), digest(build_plan(configs[1])))
            self.assertEqual(2406 if a["case"]["target"] == "bank-account" else 3006, len(build_plan(configs[0])))
            directions.setdefault((a["case"]["target"], a["case"]["dose"]), []).append(a["condition"])
        self.assertTrue(all(order.count("control") == 2 for order in directions.values()))

    def test_continuation_admits_only_complete_prefix(self):
        for admissions, wanted in (([True] * 10 + [False], 10), ([True] * 11, 10),
                ([True] * 11 + [False], 10), ([True, False, True, True], 0), ([], 0)):
            with self.subTest(admissions=admissions):
                self.assertEqual(wanted, cpu_study.complete_prefix([{"passed": passed} for passed in admissions]))

    def test_throttling_http_and_restoration_are_separate_gates(self):
        row = cpu_study.design(self.spec, 42, check=True)[0]
        config = cpu_study.config_for(self.spec, row, "check", check=True)
        measure = 1_000_000_000_000
        start = measure + 30_000_000_000
        end = measure + 70_000_000_000
        quota = row["case"]["quota_us"]
        stats = {"nr_periods": 100, "nr_throttled": 10, "throttled_usec": 200000, "usage_usec": 300000}
        zero = dict.fromkeys(stats, 0)
        def point(bound, timestamp, counters):
            return {"quota": bound, "period": 100000, "stats": counters, "observed_unix_ns": timestamp}
        observation = {"status": "completed", "target": row["case"]["target"], "apply_started_unix_ns": start,
            "release_started_unix_ns": end, "before": point(None, start-1, zero), "active": point(quota, start+1, zero),
            "late": point(quota, end-1, stats), "restored": point(None, end+1, stats)}
        receipt = {**observation, "kind": "cpu_quota", "leaseId": "a", "service": row["case"]["target"],
            "hitCount": 10, "throttling_delta": stats}
        manifest = {"measurement_start_unix_ns": measure, "fault_lease_id": "a"}
        rows = []
        for request in build_plan(config):
            at = measure + request["offset_ns"]
            rows.append({**request, "scheduled_unix_ns": at, "started_unix_ns": at, "finished_unix_ns": at+1,
                "http_status": 504 if start < at < end else 200, "outcome": "http"})
        self.assertTrue(cpu_study.audit(config, manifest, rows, observation, receipt, self.spec)["passed"])
        wrong = copy.deepcopy(rows)
        wrong[0]["http_status"] = 504
        self.assertIn("unexpected_request_or_response", cpu_study.audit(config, manifest, wrong, observation, receipt, self.spec)["errors"])
        bad = {**observation, "restored": point(quota, end+1, stats)}
        self.assertIn("cpu_timing_or_restoration_out_of_bounds", cpu_study.audit(config, manifest, rows, bad, receipt, self.spec)["errors"])
        self.assertIn("cpu_throttling_not_confirmed", cpu_study.audit(config, manifest, rows, observation, {**receipt, "hitCount": 0}, self.spec)["errors"])
        with patch.object(capacity_check, "baseline_review", return_value={"passed": False}):
            nominal_spec = {**self.spec, "constant_nominal_rate": True, "stable_faults": False}
            nominal_review = cpu_study.audit(config, manifest, rows, observation, receipt, nominal_spec)
            self.assertTrue(nominal_review["passed"])
            self.assertFalse(nominal_review["baseline_latency"]["passed"])
            stable_review = cpu_study.audit(config, manifest, rows, observation, receipt, {**self.spec, "stable_faults": True})
            self.assertIn("stable_account_baseline_latency_failed", stable_review["errors"])

    def test_restore_leaves_a_foreign_limit_intact(self):
        with patch.object(cpu_quota, "target_container", return_value="owned"), patch.object(
                cpu_quota, "sample", return_value={"quota": 7200, "period": 100000}), patch.object(cpu_quota, "update_quota") as update:
            with self.assertRaisesRegex(ValueError, "foreign CPU quota"):
                cpu_quota.restore({"target": "bank-transfer", "container": "owned", "quota_us": 5500})
            update.assert_not_called()

    def test_nominal_journal_restores_normal_then_unlimited(self):
        nominal, fault = 12000, 8000
        journal = {"target": "bank-transfer", "container": "owned", "quota_us": fault, "nominal_quota_us": nominal}
        def point(quota):
            return {"quota": quota, "period": 100000, "nano_cpus": 0}
        with patch.object(cpu_quota, "target_container", return_value="owned"), patch.object(cpu_quota, "sample",
                side_effect=[point(fault), point(nominal), point(nominal), point(None)]), patch.object(cpu_quota, "update_quota") as update:
            self.assertEqual(point(nominal), cpu_quota.restore(journal, nominal))
            self.assertEqual(point(None), cpu_quota.restore(journal))
            self.assertEqual([("owned", nominal), ("owned", -1)], [c.args for c in update.call_args_list])

    def test_nominal_workload_varies_between_pairs_only(self):
        self.spec["repetitions_per_case"] = 2
        self.spec["nominal_low_rate"] = 6
        self.spec["cases"] = [{**c, "nominal_quota_us": 38000} for c in self.spec["cases"]
                              if c["target"] == "bank-account" and c["dose"] == "strong"]
        rows = cpu_study.design(self.spec, 42)
        configs = [cpu_study.config_for(self.spec, r, "study") for r in rows]
        self.assertTrue(all(c["nominal_quota_us"] == 38000 for c in configs))
        self.assertEqual([8], [s["rps"] for s in configs[0]["traffic"]])
        self.assertEqual([6, 8, 6, 8, 8, 6, 8], [s["rps"] for s in configs[2]["traffic"]])
        for a, b in zip(configs[::2], configs[1::2]):
            self.assertEqual(build_plan(a), build_plan(b))

    def test_docker_reader_retries_transient_io_only(self):
        with patch.object(cpu_quota, "docker_read", side_effect=[OSError("pipe busy"), {"cpu": 1}]) as read, \
                patch.object(cpu_quota.time, "sleep") as sleep:
            self.assertEqual({"cpu": 1}, cpu_quota.docker_get("/stats"))
            self.assertEqual(2, read.call_count)
            sleep.assert_called_once()
        with patch.object(cpu_quota, "docker_read", side_effect=ValueError("invalid response")) as read:
            with self.assertRaises(ValueError):
                cpu_quota.docker_get("/stats")
            read.assert_called_once()

    def test_transfer_revision_preserves_seeds_and_account_case(self):
        self.spec.update(nominal_pilot=True, repetitions_per_case=2, nominal_low_rate=6)
        quotas = {"bank-account": 38000, "bank-transfer": 12000}
        self.spec["cases"] = [{**c, "nominal_quota_us": quotas[c["target"]]} for c in self.spec["cases"] if c["dose"] == "strong"]
        revised = cpu_study.revised_transfer_spec(self.spec)
        for old, new in zip(cpu_study.design(self.spec, 42), cpu_study.design(revised, 42)):
            if old["case"]["target"] == "bank-account":
                self.assertEqual(old, new)
            else:
                self.assertEqual(20000, new["case"]["nominal_quota_us"])
                self.assertEqual(build_plan(cpu_study.config_for(self.spec, old, "old")),
                                 build_plan(cpu_study.config_for(revised, new, "new")))

    def test_healthy_design_balances_cells_without_reusing_workload_seeds(self):
        all_seeds = set()
        for day, role in healthy_quota.ROLES.items():
            spec = healthy_quota.specification(self.spec, day)
            rows = cpu_study.design(spec, 42)
            self.assertEqual(12, len(rows))
            self.assertEqual({role}, {r["analysis_role"] for r in rows})
            self.assertEqual({1: 6, 2: 6}, dict(Counter(r["block"] for r in rows)))
            cells = Counter((r["case"]["target"], r["profile"], r["warmup_seconds"]) for r in rows)
            self.assertEqual({(s, p, w): 2 if s == "bank-account" else 1 for s in healthy_quota.QUOTAS
                              for p in healthy_quota.PROFILES for w in healthy_quota.WARMUPS}, dict(cells))
            for row in rows:
                self.assertNotIn(row["seed"], all_seeds)
                all_seeds.add(row["seed"])
                cfg = cpu_study.config_for(spec, row, "healthy")
                self.assertIsNone(cfg["fault"])
                self.assertIsNone(cfg["comparison_group"])
                self.assertEqual(role, cfg["quota_analysis_role"])
                self.assertEqual(row["warmup_seconds"], cfg["warmup_seconds"])
                self.assertEqual(210, cfg["traffic"][-1]["end_seconds"])

    def test_healthy_continuation_preserves_an_individual_accepted_capture(self):
        rows = [{"passed": True}, {"passed": False}]
        self.assertEqual(1, cpu_study.complete_prefix(rows, single=True))
        self.assertEqual(0, cpu_study.complete_prefix(rows))

    def test_capacity_screen_has_independent_repeats_and_unlimited_reference(self):
        spec = capacity_check.specification(self.spec)
        rows = cpu_study.design(spec, 42)
        self.assertEqual(10, len(rows))
        self.assertEqual(10, len({r["seed"] for r in rows}))
        cells = Counter((r["case"]["nominal_quota_us"], r["warmup_seconds"]) for r in rows)
        self.assertEqual({(None, 102): 2, (60000, 72): 2, (60000, 102): 2, (100000, 72): 2, (100000, 102): 2}, dict(cells))
        outcomes = []
        for row in rows:
            cfg = cpu_study.config_for(spec, row, "screen")
            self.assertIsNone(cfg["fault"])
            self.assertIsNone(cfg["comparison_group"])
            self.assertEqual(row["warmup_seconds"], cfg["warmup_seconds"])
            outcomes.append({**row, "passed": True, "audit": {
                "control_latency": {"within_review_limit": True}, "all_http_status_counts": {"200": 10}}})
        result = capacity_check.summarize(outcomes)
        self.assertEqual({"normal_quota_us": 60000, "warmup_seconds": 72}, result["candidate"])
        self.assertEqual({"normal_quota_us": 60000, "warmup_seconds": 102}, capacity_check.choose_baseline(result, 102))
        restricted = copy.deepcopy(result)
        next(c for c in restricted["cells"] if c["normal_quota_us"] == 60000 and c["warmup_seconds"] == 102)["both_repetitions_pass"] = False
        with self.assertRaises(ValueError):
            capacity_check.choose_baseline(restricted, 102)
        low_short = next(r for r in outcomes if r["case"]["nominal_quota_us"] == 60000 and r["warmup_seconds"] == 72)
        low_short["passed"] = False
        self.assertEqual(102, capacity_check.summarize(outcomes)["candidate"]["warmup_seconds"])
        next(r for r in outcomes if r["case"]["nominal_quota_us"] is None)["passed"] = False
        self.assertEqual("no_qualifying_baseline", capacity_check.summarize(outcomes)["status"])

    def test_capacity_screen_rejects_a_slow_start_hidden_by_whole_session_percentile(self):
        def requests(offset, count, latency_ms):
            return [{"offset_ns": offset * 10**9, "outcome": "http", "started_unix_ns": 0,
                     "finished_unix_ns": latency_ms * 10**6} for _ in range(count)]
        rows = requests(-10, 100, 10) + requests(10, 80, 10) + requests(10, 20, 300) + requests(100, 600, 10)
        from experiments.protocol import percentile
        review = capacity_check.latency_review(rows, percentile)
        self.assertLess(review["p95_ms"], 250)
        self.assertGreater(review["first_30s_measurement_p95_ms"], 250)
        self.assertFalse(review["within_review_limit"])

    def test_stable_fault_pairs_keep_the_verified_baseline_and_constant_load(self):
        spec = capacity_check.matched_specification(self.spec, {"normal_quota_us": 60000, "warmup_seconds": 72})
        rows = cpu_study.design(spec, 42)
        self.assertEqual(8, len(rows))
        for a, b in zip(rows[::2], rows[1::2]):
            ca, cb = [cpu_study.config_for(spec, r, "stable") for r in (a, b)]
            self.assertEqual(build_plan(ca), build_plan(cb))
            self.assertEqual({"control", "treatment"}, {a["condition"], b["condition"]})
            for cfg in (ca, cb):
                self.assertEqual(60000, cfg["nominal_quota_us"])
                self.assertEqual(72, cfg["warmup_seconds"])
                self.assertEqual([{"start_seconds": 0, "end_seconds": 210, "rps": 8}], cfg["traffic"])
        with self.assertRaises(ValueError):
            capacity_check.matched_specification(self.spec, {"normal_quota_us": 38000, "warmup_seconds": 72})

    def test_stable_baseline_review_excludes_the_fault_interval(self):
        from experiments.protocol import percentile
        def request(seconds, latency_ms):
            return {"offset_ns": seconds * 10**9, "outcome": "http",
                    "started_unix_ns": 0, "finished_unix_ns": latency_ms * 10**6}
        rows = [request(t, 100) for t in (-10, 10, 40)] + [request(100, 5000)]
        self.assertTrue(capacity_check.baseline_review(rows, percentile)["passed"])
        rows[0] = request(-10, 300)
        self.assertFalse(capacity_check.baseline_review(rows, percentile)["passed"])
        rows[0] = {"offset_ns": -10 * 10**9, "outcome": "generator_drop"}
        self.assertFalse(capacity_check.baseline_review(rows, percentile)["passed"])

    def test_dose_screen_selects_the_weakest_observable_intervention(self):
        spec = capacity_check.dose_specification(self.spec, {"normal_quota_us": 60000, "warmup_seconds": 102})
        rows = cpu_study.design(spec, 42)
        self.assertEqual(4, len(rows))
        self.assertEqual({20000, 24000}, {r["case"]["quota_us"] for r in rows})
        for a, b in zip(rows[::2], rows[1::2]):
            self.assertEqual(build_plan(cpu_study.config_for(spec, a, "dose")),
                             build_plan(cpu_study.config_for(spec, b, "dose")))
        sessions = [{**r, "passed": True} for r in rows]
        contrasts = [{"comparison_group": "study:" + a["pair_id"], "measurements": {
            "control": {"client_p95_ms": 100, "http_error_fraction": 0},
            "treatment": {"client_p95_ms": 300, "http_error_fraction": 0}}} for a in rows[::2]]
        metrics = {"paired_request_contrasts": contrasts}
        self.assertEqual(24000, capacity_check.dose_report(metrics, sessions)["selected_quota_us"])
        weak = next(x for x in contrasts if "dose-024" in x["comparison_group"])
        weak["measurements"]["treatment"]["client_p95_ms"] = 120
        self.assertEqual(20000, capacity_check.dose_report(metrics, sessions)["selected_quota_us"])
        for contrast in contrasts:
            contrast["measurements"]["treatment"]["client_p95_ms"] = 120
        self.assertEqual("no_qualified_dose", capacity_check.dose_report(metrics, sessions)["status"])
        weak["measurements"]["treatment"]["http_error_fraction"] = .02
        self.assertEqual(24000, capacity_check.dose_report(metrics, sessions)["selected_quota_us"])
        sessions[0]["passed"] = False
        with self.assertRaises(ValueError):
            capacity_check.dose_report(metrics, sessions)

    def test_selected_dose_confirmation_uses_four_pairs_and_fresh_seeds(self):
        baseline = {"normal_quota_us": 60000, "warmup_seconds": 102}
        initial = capacity_check.confirmation_specification(self.spec, baseline, 20000, [])
        excluded = {r["seed"] for r in cpu_study.design(initial, 42)}
        spec = capacity_check.confirmation_specification(self.spec, baseline, 20000, excluded)
        rows = cpu_study.design(spec, 42)
        self.assertEqual(8, len(rows))
        self.assertFalse({r["seed"] for r in rows} & excluded)
        self.assertEqual(4, len({r["seed"] for r in rows}))
        self.assertEqual(2, sum(a["condition"] == "control" for a in rows[::2]))
        for a, b in zip(rows[::2], rows[1::2]):
            ca, cb = [cpu_study.config_for(spec, r, "confirm") for r in (a, b)]
            self.assertEqual(build_plan(ca), build_plan(cb))
            self.assertEqual({20000}, {a["case"]["quota_us"], b["case"]["quota_us"]})
            self.assertEqual(102, ca["warmup_seconds"])

    def test_response_quarantine_counts_as_attempt_only_for_single_sessions(self):
        rows = [{"passed": True}, {"passed": False, "disposition": "quarantined_http_5xx"}, {"passed": True}]
        self.assertEqual(3, cpu_study.complete_prefix(rows, single=True))
        self.assertEqual(0, cpu_study.complete_prefix(rows))

    def test_quarantine_requires_http_5xx_and_complete_structural_checks(self):
        request = {"seq": 1, "outcome": "http", "http_status": 504}
        manifest = {"config": {"fault": None}, "stack_before": {"service": "same"}}
        row = {"passed": False, "audit": {"errors": ["unexpected_request_or_response"]},
               "stack_after": manifest["stack_before"], "db_after": cpu_study.EXPECTED_DB, "run_path": "run"}
        checked = {"status": "completed", "quality_passed": True}
        with patch.object(cpu_study, "read_jsonl", return_value=[request]), \
                patch.object(cpu_study, "cpu_files", return_value=({}, {})), \
                patch.object(cpu_study, "audit", return_value={"passed": True}) as audit:
            self.assertTrue(cpu_study.response_only_quarantine(row, {"healthy_quota_day": 2}, manifest, checked))
            self.assertEqual(504, request["http_status"])
            self.assertEqual(200, audit.call_args.args[2][0]["http_status"])
            self.assertFalse(cpu_study.response_only_quarantine(row, {}, manifest, checked))
            self.assertFalse(cpu_study.response_only_quarantine(row, {"healthy_quota_day": 2}, manifest,
                             {**checked, "quality_passed": False}))
            measured_failure = {"status": "failed", "quality_passed": False,
                                "errors": ["healthy_session_contains_failed_requests"]}
            self.assertTrue(cpu_study.response_only_quarantine(row, {"healthy_quota_day": 2}, manifest, measured_failure))
            structural_failure = {**measured_failure, "errors": [
                "healthy_session_contains_failed_requests", "trace_context_mismatch"]}
            self.assertFalse(cpu_study.response_only_quarantine(row, {"healthy_quota_day": 2}, manifest, structural_failure))
            request["http_status"] = 400
            self.assertFalse(cpu_study.response_only_quarantine(row, {"healthy_quota_day": 2}, manifest, checked))
            request["http_status"] = 504
            audit.return_value = {"passed": False}
            self.assertFalse(cpu_study.response_only_quarantine(row, {"healthy_quota_day": 2}, manifest, checked))

    def test_healthy_validation_requires_later_calendar_date(self):
        calibration = Path("day1")
        normal = [{"case": {"target": s, "nominal_quota_us": q}, "condition": "control"}
                  for s, q in healthy_quota.QUOTAS.items()]
        prior = [{"analysis_role": "calibration", "collection_day": 1, "seed": i, "run_path": "run"} for i in range(12)]

        def read(path):
            if path.name == "study.json":
                return {"source": {"fingerprint": "same"}}
            if path.name == "manifest.json":
                return {"capture_end_unix_ns": 42}
            return {"sessions": prior if path.parent == calibration else normal}

        with patch.object(cpu_study, "verify", return_value={"status": "completed"}), \
                patch.object(cpu_study, "plan_path", return_value=calibration), patch.object(cpu_study, "file_hash", return_value="proof"), \
                patch.object(cpu_study, "read", side_effect=read), patch.object(healthy_quota, "local_date", return_value=date(2026, 11, 4)):
            with self.assertRaisesRegex(ValueError, "later Istanbul calendar date"):
                cpu_study.healthy_evidence(2, calibration, {"fingerprint": "same"})

    def test_cpu_boundaries_and_rank_ties_are_explicit(self):
        label = {"healthy_control": False, "inject_start_unix_ns": 61, "inject_end_unix_ns": 151}
        self.assertEqual("boundary_unknown", scoring.phase(label, {"window_start_unix_ns": 60, "asof_unix_ns": 70}, 60))
        self.assertEqual("injection_overlap", scoring.phase(label, {"window_start_unix_ns": 70, "asof_unix_ns": 80}, 60))
        group = [{"service": service, "heads": {scoring.METHOD: {"score": value, "threshold": threshold}}}
            for service, value, threshold in (("a", 4, 2), ("b", 6, 3), ("c", 3, 2))]
        self.assertEqual((1, 2, False), tuple(scoring.rank(group, "a", ["a", "b", "c"])[k]
            for k in ("best_rank", "worst_rank", "unique_top1")))
        self.assertIsNone(scoring.rank(group[:-1], "a", ["a", "b", "c"]))

    def test_counter_windows_keep_zero_missing_and_throttling_distinct(self):
        ns = cpu_counter_pilot.NS
        samples = []
        for i, second in enumerate((1, 3, 5, 7, 9)):
            for service, periods, throttled in (("bank-account", 20 * i, 5 * i), ("bank-gateway", 0, 0)):
                at = second * ns
                samples.append({"service": service, "container": service, "read_started_unix_ns": at - 1,
                    "observed_unix_ns": at, "read_elapsed_ns": 1, "counters": {
                        "periods": periods, "throttled_periods": throttled, "throttled_time": throttled * ns // 10}})
        rows, errors = cpu_counter_pilot.feature_rows(samples, 0, 2)
        self.assertFalse(errors)
        by_key = {(r["service"], r["window_index"]): r for r in rows}
        account = by_key["bank-account", 0]
        self.assertEqual((0.25, 0.25), (account["throttled_period_fraction"], account["throttled_seconds_per_second"]))
        self.assertEqual(10 * ns, account["asof_unix_ns"])
        self.assertIsNone(by_key["bank-gateway", 0]["throttled_period_fraction"])
        self.assertEqual(0, by_key["bank-gateway", 0]["throttled_seconds_per_second"])
        self.assertIsNone(by_key["bank-account", 1]["throttled_seconds_per_second"])
        samples[-2]["counters"]["periods"] = 0
        _, errors = cpu_counter_pilot.feature_rows(samples, 0, 2)
        self.assertIn("counter_reset_or_order", errors)
