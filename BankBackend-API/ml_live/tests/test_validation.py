import json
import os
from collections import Counter
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from experiments import cpu_quota
from experiments.protocol import REPO, atomic_json, build_plan, load_config
from ml_live import independent_http, validation
from ml_live.resources import sample
from scripts import evaluate_live_application_faults as application, evaluate_window_trace_loss as trace_loss


class ValidationTests(unittest.TestCase):
    def test_independent_http_plan_balances_three_rounds_and_preserves_test_pairing(self):
        images = {"bank-transfer": "current", "bank-risk": "current-risk"}
        profile = {"docker_cpus": 8, "power_scheme": "fixed"}
        with tempfile.TemporaryDirectory(dir=REPO.parent / "tmp") as directory:
            with patch.object(validation, "STUDIES", Path(directory)), patch.object(validation, "current_source", return_value={}), \
                 patch.object(validation, "no_observer"), patch.object(validation, "model_binding", return_value={"images": {"bank-transfer": "training"}}), \
                 patch.object(validation, "stack_snapshot", return_value={name: {"image_id": image} for name, image in images.items()}), \
                 patch.object(independent_http, "host_profile", return_value=profile):
                registered = application.independent_registration()
                study = Path(validation.new_plan(application_faults=registered, independent_http_study=True))
                plan = validation.verify_plan(study)
                self.assertEqual(independent_http.SCOPE, plan["scope"])
                self.assertEqual(images, plan["application_images"])
                self.assertEqual({"bank-transfer": "training"}, plan["training_images"])
                self.assertEqual(profile, plan["host_profile"])
                self.assertFalse(plan["training_data"])
                self.assertEqual(24, len(plan["rows"]))
                firsts = plan["rows"][::2]
                self.assertEqual({"control": 6, "treatment": 6}, Counter(row["condition"] for row in firsts))
                self.assertEqual(12, len({row["seed"] for row in firsts}))
                for round_no in range(1, 4):
                    self.assertEqual({cell[0] for cell in independent_http.CELLS},
                                     {row["cell"] for row in firsts if row["round"] == round_no})
                for first, second in zip(firsts, plan["rows"][1::2], strict=True):
                    self.assertEqual(first["pair_id"], second["pair_id"])
                    self.assertEqual(first["seed"], second["seed"])
                    a, b = [load_config(study / f"session-{row['ordinal']:03d}.json") for row in (first, second)]
                    self.assertEqual(build_plan(a), build_plan(b))
                    self.assertEqual(("test", "test"), (a["partition"], b["partition"]))
                    control, treatment = (a, b) if first["condition"] == "control" else (b, a)
                    self.assertIsNone(control["fault"])
                    self.assertEqual((first["case"]["target"], "error", "transfer"),
                                     tuple(treatment["fault"][key] for key in ("target", "kind", "scope")))

    def test_independent_host_profile_requires_fixed_linux_vm_resources(self):
        scheme = "381b4222-f694-41f0-9685-ff5bb260df2e"
        with patch.object(independent_http, "command", side_effect=(scheme, "8|8589934592|2|29.0.0")):
            result = independent_http.host_profile()
        self.assertEqual((scheme, 8, 8589934592), (result["power_scheme"], result["docker_cpus"], result["docker_memory_bytes"]))
        with patch.object(independent_http, "command", side_effect=(scheme, "8|8589934592|1|29.0.0")):
            with self.assertRaisesRegex(ValueError, "effective Docker resources"):
                independent_http.host_profile()

    def test_independent_trace_summary_keeps_the_event_as_the_analysis_unit(self):
        method = "p95_elapsed"
        paired_mask = {"identical": False, "contiguous": {"methods": {method: {"candidate": "bank-account"}}},
                       "random": {"methods": {method: {"candidate": "bank-transfer"}}}}
        event = {"run": "evaluated", "window_index": 6, "target": "bank-account", "mix": "balanced",
                 "mask_status": "paired", "paired_masks": [paired_mask, paired_mask],
                 "healthy_windows": 6, "healthy_5xx_candidates": 0}
        missing = {**event, "run": "missing", "window_index": None, "paired_masks": [], "mask_status": "no_full_application_alarm"}
        result = application.independent_trace_summary({"events": [event, missing], "controls": []}, trace_loss.summarize, [method])
        self.assertEqual(2, result["by_cell"]["account-balanced"]["events"])
        self.assertEqual(1, result["by_cell"]["account-balanced"]["no_full_alarm"])
        self.assertEqual({"correct": 1, "wrong": -1, "abstained": 0},
                         result["event_contrasts"][0]["contiguous_minus_random_fraction"][method])
        self.assertIsNone(result["event_contrasts"][1]["contiguous_minus_random_fraction"])

    def test_risk_allows_read_only_cpu_baseline_but_remains_excluded_from_quota_worker(self):
        identifier = "f" * 64
        with patch.object(cpu_quota, "command", side_effect=(identifier, "max 100000")) as command:
            with self.assertRaisesRegex(ValueError, "Unknown CPU target"):
                cpu_quota.target_container("bank-risk")
            command.assert_not_called()
            with patch.object(cpu_quota, "sample", return_value={"quota": None, "period": 100000, "nano_cpus": 0}) as sample:
                cpu_quota.kernel_baseline("bank-risk")
            sample.assert_called_once_with(identifier)
            self.assertEqual(command.call_args_list[0].args, (*cpu_quota.COMPOSE, "ps", "-q", "bank-risk"))
            self.assertEqual(command.call_args_list[1].args, ("docker", "exec", identifier, "cat", "/sys/fs/cgroup/cpu.max"))

    def test_registered_pairs_share_workload_have_new_seeds_and_fixed_doses(self):
        with tempfile.TemporaryDirectory(dir=REPO.parent / "tmp") as directory:
            with patch.object(validation, "STUDIES", Path(directory)), patch.object(validation, "current_source", return_value={}), patch.object(validation, "no_observer"):
                path = Path(validation.new_plan())
                plan = validation.verify_plan(path)
                self.assertEqual(4, len(plan["rows"]))
                configs = [load_config(path / f"session-{n:03d}.json") for n in range(1, 5)]
                self.assertEqual(build_plan(configs[0]), build_plan(configs[1]))
                self.assertEqual(build_plan(configs[2]), build_plan(configs[3]))
                self.assertNotEqual(configs[0]["seed"], configs[2]["seed"])
                self.assertIsNone(configs[0]["fault"])
                self.assertEqual(20000, configs[1]["fault"]["quota_us"])
                self.assertEqual(8000, configs[2]["fault"]["quota_us"])
                self.assertIsNone(configs[3]["fault"])
                self.assertFalse(plan["training_data"])
                self.assertFalse(plan["model_refit"])
                self.assertTrue(plan["acceptance"]["detection_success_is_not_an_acceptance_gate"])
                self.assertEqual(2, plan["protocol_revision"])
                self.assertEqual("control", plan["startup_check"]["condition"])
                self.assertEqual(100, load_config(path / "session-000.json")["duration_seconds"])
                prep = [load_config(path / f"preconditioning-{n:03d}.json") for n in range(5)]
                self.assertEqual(build_plan(prep[1]), build_plan(prep[2]))
                self.assertEqual(build_plan(prep[3]), build_plan(prep[4]))
                self.assertTrue(all(p["fault"] is None and "nominal_quota_us" not in p for p in prep))
                self.assertEqual(144, len(build_plan(prep[0])))
                config = path / "session-001.json"
                body = json.loads(config.read_bytes())
                atomic_json(config, {**body, "seed": body["seed"] + 1})
                with self.assertRaisesRegex(ValueError, "request plan differs"):
                    validation.verify_plan(path)

    def test_account_cpu_repeats_use_identical_traffic_and_alternate_order(self):
        images = {"bank-account": {"image_id": "local-account"}}
        with tempfile.TemporaryDirectory(dir=REPO.parent / "tmp") as directory:
            with (patch.object(validation, "STUDIES", Path(directory)),
                  patch.object(validation, "LOCK", Path(directory) / "experiment.lock"),
                  patch.object(validation, "BATCH_LOCK", Path(directory) / "batch.lock"),
                  patch.object(validation, "current_source", return_value={}),
                  patch.object(validation, "no_observer"),
                  patch.object(validation, "stack_snapshot", return_value=images)):
                path = Path(validation.new_plan(account_cpu_repeat=True))
                plan = validation.verify_plan(path)
                self.assertTrue(plan["account_cpu_repeat"])
                self.assertEqual({"bank-account": "local-account"}, plan["application_images"])
                self.assertEqual(["control", "treatment", "treatment", "control"],
                                 [row["condition"] for row in plan["rows"]])
                configs = [load_config(path / f"session-{n:03d}.json") for n in range(1, 5)]
                self.assertEqual([None, 20000, 20000, None],
                                 [config["fault"]["quota_us"] if config["fault"] else None for config in configs])
                self.assertTrue(all(config["traffic"] == [{"start_seconds": 0, "end_seconds": 210, "rps": 8}]
                                    and config["nominal_quota_us"] == 60000 for config in configs))
                self.assertEqual(build_plan(configs[0]), build_plan(configs[1]))
                self.assertEqual(build_plan(configs[2]), build_plan(configs[3]))
                self.assertNotEqual(configs[0]["seed"], configs[2]["seed"])

    def test_mild_account_repeat_binds_the_registered_dose_and_accepts_a_null_pressure_outcome(self):
        with tempfile.TemporaryDirectory(dir=REPO.parent / "tmp") as directory:
            root = Path(directory)
            with (patch.object(validation, "STUDIES", root),
                  patch.object(validation, "LOCK", root / "experiment.lock"),
                  patch.object(validation, "BATCH_LOCK", root / "batch.lock"),
                  patch.object(validation, "current_source", return_value={}),
                  patch.object(validation, "no_observer"),
                  patch.object(validation, "stack_snapshot", return_value={"bank-account": {"image_id": "local"}})):
                path = Path(validation.new_plan(account_cpu_repeat=True, account_cpu_quota_us=30000))
                plan = validation.verify_plan(path)
                self.assertEqual(30000, plan["account_cpu_quota_us"])
                self.assertEqual((0, 0), (plan["spec"]["minimum_throttled_periods"], plan["spec"]["minimum_throttled_usec"]))
                control = load_config(path / "session-001.json")
                treatment = load_config(path / "session-002.json")
                self.assertNotIn("accept_zero_cpu_pressure", control)
                self.assertIs(treatment["accept_zero_cpu_pressure"], True)
                self.assertEqual(30000, treatment["fault"]["quota_us"])
                self.assertEqual(build_plan(control), build_plan(treatment))

    def test_nominal_account_study_freezes_four_no_fault_workloads_and_a_shadow_rule(self):
        with tempfile.TemporaryDirectory(dir=REPO.parent / "tmp") as directory:
            root = Path(directory)
            with (patch.object(validation, "STUDIES", root),
                  patch.object(validation, "LOCK", root / "experiment.lock"),
                  patch.object(validation, "BATCH_LOCK", root / "batch.lock"),
                  patch.object(validation, "current_source", return_value={}),
                  patch.object(validation, "no_observer"),
                  patch.object(validation, "stack_snapshot", return_value={"bank-account": {"image_id": "local"}})):
                path = Path(validation.new_plan(account_cpu_nominal=True))
                plan = validation.verify_plan(path)
                self.assertEqual(validation.ACCOUNT_CPU_SHADOW, plan["shadow_policy"])
                self.assertTrue(plan["spec"]["constant_nominal_rate"])
                self.assertFalse(plan["spec"].get("stable_faults", False))
                self.assertEqual(42, plan["acceptance"]["window_count_per_session"])
                configs = [load_config(path / f"session-{i:03d}.json") for i in range(1, 5)]
                self.assertEqual(["balanced", "write-heavy", "write-heavy", "balanced"],
                                 [cfg["workload_mix"] for cfg in configs])
                self.assertEqual([8, 10, 10, 8], [cfg["traffic"][0]["rps"] for cfg in configs])
                self.assertTrue(all(cfg["fault"] is None and cfg["nominal_quota_us"] == 60000
                                    and cfg["duration_seconds"] == 420 for cfg in configs))
                self.assertEqual(4, len({cfg["seed"] for cfg in configs}))

    def test_lease_restores_quota_even_when_live_observer_failed(self):
        runner = SimpleNamespace(manifest={"run_path": "unused", "measurement_end_unix_ns": 0})
        lease = validation.LiveLease(runner)
        with patch("experiments.cpu_quota.CpuLease.close") as close, patch.object(validation.session_binding, "GRANT", Path("does-not-exist")):
            lease.close()
            lease.close()
            close.assert_called_once()

    def test_live_application_lease_renews_fault_without_replacing_owner(self):
        with tempfile.TemporaryDirectory(dir=REPO.parent / "tmp") as directory:
            root = Path(directory)
            lock = root / "experiment.lock"
            fault = root / "account-fault.json"
            owner = {"pid": os.getpid(), "run_id": "capture", "run_path": directory}
            atomic_json(lock, owner)
            config = {"purpose": "live_application_fault_v1",
                      "fault": {"target": "bank-account", "kind": "delay", "delay_ms": 700, "scope": "transfer"}}
            now = time.time_ns()
            runner = SimpleNamespace(config=config, manifest={**owner, "config": config, "fault_lease_id": "live-owner",
                                     "fault_start_unix_ns": now, "fault_end_unix_ns": now + 60 * 10**9})
            lease = validation.LiveRunner.fault_lease(runner).lease
            with patch("experiments.engine.LOCK", lock), patch("experiments.engine.CONTROL", root):
                lease._write()
                first_expiry = json.loads(fault.read_bytes())["validUntilUtc"]
                time.sleep(.002)
                lease._write()
                second = json.loads(fault.read_bytes())
                self.assertGreater(second["validUntilUtc"], first_expiry)
                self.assertEqual(700, second["delayMs"])
                self.assertEqual("transfer", second["scope"])
                self.assertEqual(owner, json.loads(lock.read_bytes()))
                lease.close()
                self.assertEqual(0, json.loads(fault.read_bytes())["delayMs"])

    def test_application_pairs_cross_workloads_and_preserve_pair_order_and_traffic(self):
        with tempfile.TemporaryDirectory(dir=REPO.parent / "tmp") as directory:
            with patch.object(validation, "STUDIES", Path(directory)), patch.object(validation, "current_source", return_value={}), patch.object(validation, "no_observer"):
                path = Path(validation.new_plan(application_faults=application.trace_registration()))
                plan = validation.verify_plan(path)
                self.assertIsNone(plan["startup_check"])
                self.assertFalse((path / "session-000.json").exists())
                self.assertEqual(8, len(plan["rows"]))
                self.assertEqual(4, len({row["seed"] for row in plan["rows"]}))
                crossings = set()
                for first, second in zip(plan["rows"][::2], plan["rows"][1::2], strict=True):
                    a, b = [load_config(path / f"session-{row['ordinal']:03d}.json") for row in (first, second)]
                    self.assertEqual(build_plan(a), build_plan(b))
                    self.assertEqual(first["case"], second["case"])
                    self.assertTrue(all("nominal_quota_us" not in c and "cpu_target" not in c for c in (a, b)))
                    control, treatment = (a, b) if first["condition"] == "control" else (b, a)
                    self.assertIsNone(control["fault"])
                    self.assertEqual(first["case"]["kind"], treatment["fault"]["kind"])
                    crossings.add((first["case"]["kind"], treatment["workload_family"], first["condition"]))
                self.assertEqual({("delay", "8", "control"), ("delay", "10", "treatment"),
                                  ("error", "8", "treatment"), ("error", "10", "control")}, crossings)

    def test_phase_uses_confirmed_hits_for_full_intervention(self):
        manifest = {"fault_start_unix_ns": 60, "fault_end_unix_ns": 150}
        receipt = (61, 149)
        self.assertEqual("healthy", application.window_phase(50, 60, manifest, receipt))
        self.assertEqual("boundary", application.window_phase(60, 70, manifest, receipt))
        self.assertEqual("intervention", application.window_phase(70, 80, manifest, receipt))
        self.assertEqual("boundary", application.window_phase(140, 150, manifest, receipt))
        self.assertEqual("recovery", application.window_phase(150, 160, manifest, receipt))
        self.assertEqual("healthy", application.window_phase(60, 70, manifest, None))

    def test_multihop_plan_binds_frozen_http_rule_and_scopes_faults_to_transfers(self):
        with tempfile.TemporaryDirectory(dir=REPO.parent / "tmp") as directory:
            with patch.object(validation, "STUDIES", Path(directory)), patch.object(validation, "current_source", return_value={}), patch.object(validation, "no_observer"):
                registration = application.trace_registration(http_chain=True)
                path = Path(validation.new_plan(application_faults=registration))
                plan = validation.verify_plan(path)
                self.assertEqual("independent_multihop_http_source_validation", plan["scope"])
                self.assertEqual("combined", plan["application_faults"]["http_chain"]["primary_method"])
                cases = set()
                for first, second in zip(plan["rows"][::2], plan["rows"][1::2], strict=True):
                    a, b = [load_config(path / f"session-{row['ordinal']:03d}.json") for row in (first, second)]
                    self.assertEqual(build_plan(a), build_plan(b))
                    control, treatment = (a, b) if first["condition"] == "control" else (b, a)
                    self.assertIsNone(control["fault"])
                    self.assertEqual(("error", "transfer"), (treatment["fault"]["kind"], treatment["fault"]["scope"]))
                    cases.add((treatment["fault"]["target"], treatment["workload_family"], first["condition"]))
                self.assertEqual({("bank-account", "8", "control"), ("bank-account", "10", "treatment"),
                                  ("bank-risk", "8", "treatment"), ("bank-risk", "10", "control")}, cases)

    def test_risk_http_check_registers_one_control_first_pair(self):
        with tempfile.TemporaryDirectory(dir=REPO.parent / "tmp") as directory:
            with patch.object(validation, "STUDIES", Path(directory)), patch.object(validation, "no_observer"):
                registration = application.trace_registration(http_chain=True)
                path = Path(validation.new_plan(application_faults=registration, risk_pair=True))
                plan = validation.verify_plan(path)
                self.assertEqual("technical_risk_http_source_check", plan["scope"])
                self.assertIsNone(plan["startup_check"])
                self.assertFalse(plan["training_data"])
                self.assertEqual(["control", "treatment"], [row["condition"] for row in plan["rows"]])
                control, treatment = [load_config(path / f"session-{ordinal:03d}.json") for ordinal in (1, 2)]
                self.assertEqual(build_plan(control), build_plan(treatment))
                self.assertIsNone(control["fault"])
                self.assertEqual(("bank-risk", "error", "transfer"),
                                 tuple(treatment["fault"][key] for key in ("target", "kind", "scope")))
                self.assertEqual(("10", "write-heavy"), (treatment["workload_family"], treatment["workload_mix"]))

    def test_guarded_http_check_pins_new_transfer_and_three_matched_pairs(self):
        training_images = {"bank-transfer": "old", "bank-risk": "same"}
        running = {"bank-transfer": {"image_id": "new"}, "bank-risk": {"image_id": "same"}}
        with tempfile.TemporaryDirectory(dir=REPO.parent / "tmp") as directory:
            with patch.object(validation, "STUDIES", Path(directory)), patch.object(validation, "current_source", return_value={}), \
                 patch.object(validation, "no_observer"), patch.object(validation, "model_binding", return_value={"images": training_images}), \
                 patch.object(validation, "stack_snapshot", return_value=running):
                registration = application.trace_registration(http_chain=True)
                path = Path(validation.new_plan(application_faults=registration, guarded_http_check=True))
                plan = validation.verify_plan(path)
                self.assertEqual(validation.GUARDED_HTTP_CHECK_SCOPE, plan["scope"])
                self.assertEqual({"bank-transfer": "new", "bank-risk": "same"}, plan["application_images"])
                self.assertEqual(3, len({row["seed"] for row in plan["rows"]}))
                for pair, target in enumerate(("bank-account", "bank-risk", "bank-transfer")):
                    rows = plan["rows"][pair * 2:pair * 2 + 2]
                    configs = [load_config(path / f"session-{row['ordinal']:03d}.json") for row in rows]
                    self.assertEqual(build_plan(configs[0]), build_plan(configs[1]))
                    self.assertIsNone(configs[0]["fault"])
                    self.assertEqual(target, configs[1]["fault"]["target"])
                    self.assertEqual("transfer", configs[1]["fault"]["scope"])
                balanced_path = Path(validation.new_plan(application_faults=registration, guarded_http_check=True,
                                                        guarded_http_profile="balanced"))
                balanced = validation.verify_plan(balanced_path)
                self.assertEqual("balanced", balanced["guarded_http_profile"])
                self.assertEqual(6, len(balanced["rows"]))
                self.assertTrue(all((row["case"]["rate"], row["case"]["mix"]) == (8, "balanced") for row in balanced["rows"]))
                self.assertFalse({row["seed"] for row in balanced["rows"]} & {row["seed"] for row in plan["rows"]})
                for control, treatment in zip(balanced["rows"][::2], balanced["rows"][1::2], strict=True):
                    self.assertEqual(control["request_plan_sha256"], treatment["request_plan_sha256"])
                running["bank-risk"]["image_id"] = "unrelated"
                with self.assertRaisesRegex(ValueError, "only bank-transfer"):
                    validation.new_plan(application_faults=registration, guarded_http_check=True)
                self.assertEqual(2, len(list(Path(directory).iterdir())))

    def test_guarded_link_loss_distinguishes_missing_hop_from_local_transfer(self):
        from ml_live.http_source import TRANSFER_RESPONSE_STAGE
        from ml_live.tests.test_http_error_sources import SERVER, path, span

        original = {}
        for trace_id in range(5):
            original.update(path(trace_id))
            original[trace_id, "receive"][TRANSFER_RESPONSE_STAGE] = "before_handler"
        self.assertTrue(application.replay_link_loss(original, 0, 10, SERVER, "bank-transfer")["passed"])
        for trace_id in range(5):
            original[trace_id, "receive"][TRANSFER_RESPONSE_STAGE] = "handler"
            original[trace_id, "downstream-send"] = span("bank-transfer", 3, "System.Net.Http", "receive", 503)
            original[trace_id, "downstream-server"] = span("bank-risk", 2, SERVER, "downstream-send", 503)
        result = application.replay_link_loss(original, 0, 10, SERVER, "bank-risk")
        self.assertTrue(result["passed"])
        self.assertEqual("bank-transfer", result["scenarios"]["both"]["original"]["candidate"])
        self.assertIsNone(result["scenarios"]["both"]["guarded"]["candidate"])

    def test_failed_http_preserves_capture_interval_logs_and_docker_errors(self):
        manifest = {"capture_start_unix_ns": 1_000_000_000, "capture_end_unix_ns": 3_000_000_000}

        def write_logs(args, **kwargs):
            self.assertEqual(["rtk", "proxy", *validation.COMPOSE, "logs"], args[:7])
            self.assertEqual(validation.utc(1_000_000_000), args[args.index("--since") + 1])
            self.assertEqual(validation.utc(3_000_000_000), args[args.index("--until") + 1])
            self.assertEqual(validation.subprocess.STDOUT, kwargs["stderr"])
            kwargs["stdout"].write(b"bank-account: service error\n")
            return SimpleNamespace(returncode=1)

        with tempfile.TemporaryDirectory(dir=REPO.parent / "tmp") as directory:
            study = Path(directory)
            with patch.object(validation.subprocess, "run", side_effect=write_logs):
                result = validation.save_failed_http_logs(study, Path("capture"), manifest)
            self.assertEqual(1, result["exit_code"])
            self.assertEqual(b"bank-account: service error\n", (study / result["file"]).read_bytes())

    def test_evaluation_resume_only_reuses_sealed_bound_output(self):
        with tempfile.TemporaryDirectory(dir=REPO.parent / "tmp") as directory:
            output = Path(directory) / "result.json"
            seal = output.with_name("result-seal.json")
            self.assertIsNone(application.existing_evaluation(output, {"binding": "same"}))
            atomic_json(output, {"binding": "same"})
            with self.assertRaisesRegex(ValueError, "incomplete"):
                application.existing_evaluation(output, {"binding": "same"})
            atomic_json(seal, {"evaluation_sha256": validation.hashed(output)})
            self.assertEqual({"binding": "same"}, application.existing_evaluation(output, {"binding": "same"}))
            with self.assertRaisesRegex(ValueError, "binding differs"):
                application.existing_evaluation(output, {"binding": "other"})

    def test_windows_process_accounting_reports_live_process(self):
        import os
        result = sample(os.getpid())
        if os.name == "nt":
            self.assertTrue(result["available"])
            self.assertGreaterEqual(result["cpu_seconds"], 0)
            self.assertGreater(result["working_set_bytes"], 0)
