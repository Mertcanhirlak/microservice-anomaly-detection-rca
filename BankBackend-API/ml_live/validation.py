"""Preregistered matched engineering pilot. No fitting or threshold selection."""

from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import time
import uuid

from experiments import cpu_counter_pilot, cpu_study
from experiments.cpu_quota import COMPOSE, DOCKER_CONTEXT, CpuLease, CpuRunner, kernel_baseline
from experiments.engine import FaultLease, command, source_snapshot, stack_snapshot, utc, validate
from experiments.fault_quality import audit_http
from experiments.fault_study import BATCH_LOCK, EXPECTED_DB, database_state
from experiments.healthy_repeats import ensure_ready
from experiments.matched_pilot import isolate_spool, model_binding
from experiments.power import keep_awake
from experiments.protocol import CONTROL, LOCK, REPO, SERVICES, atomic_json, build_plan, digest, load_config, percentile
from ml_api.inference import FrozenInference
from ml_api.replay import http_json
from ml_live import session_binding
from ml_live.http_source import LEGACY_POLICY_VERSION, POLICY_VERSION
from ml_live.monitor import STATE
from ml_live.replay import equivalent
from ml_live.stream import WindowStream
from ml_live.normalize import records
from ml_live import independent_http, preconditioning
from ml_models.v2_training import process_alive

STUDIES = REPO / "experiments/studies"
URL = "http://127.0.0.1:18100"
OBSERVER_STARTUP = "isolated archive backfill; ready at least 10 seconds before measurement"


def read(path):
    return json.loads(Path(path).read_bytes())


def hashed(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def require(value, message):
    if not value:
        raise ValueError(message)


def lines(path):
    with Path(path).open(encoding="utf-8") as source:
        for line in source:
            if line.strip():
                yield json.loads(line)


def confined(path):
    path = Path(path).resolve()
    require(path.is_relative_to(STUDIES.resolve()), "Use a local experiments/studies directory")
    return path


def no_observer():
    owner = STATE / "owner.json"
    require(not owner.exists() or not process_alive(read(owner)["pid"]), "Stop the ordinary live monitor before this pilot")


def current_source():
    names = [*sorted((REPO / "ml_live").glob("*.py")), *sorted((REPO / "ml_api").glob("*.py")),
             *sorted((REPO / "experiments").glob("*.py")), *sorted((REPO / "ml_data").glob("*.py")),
             *sorted((REPO / "ml_models").glob("*.py")), REPO / "compose.microservices.yml",
             REPO / "ml_data/feature_policy.json", REPO / "ml_api/contract.json",
             REPO / "scripts/live_validation.py", REPO / "scripts/live_monitor.py",
             REPO / "scripts/Collect-LiveValidation.ps1", REPO / "scripts/Assert-ExperimentIdle.ps1"]
    return {p.relative_to(REPO).as_posix(): hashed(p) for p in names}


RISK_HTTP_CHECK_SCOPE = "technical_risk_http_source_check"
RISK_HTTP_CHECK_CASE = {"target": "bank-risk", "kind": "error", "scope": "transfer", "rate": 10, "mix": "write-heavy"}
ACCOUNT_CPU_CASE = {"target": "bank-account", "rate": 8, "mix": "balanced", "nominal_quota_us": 60000, "quota_us": 20000}
ACCOUNT_CPU_ORDERS = (("control", "treatment"), ("treatment", "control"))
ACCOUNT_CPU_QUOTAS = range(20_000, 40_001)
ACCOUNT_CPU_NOMINAL_SECONDS = 420
ACCOUNT_CPU_NOMINAL_CASES = tuple(
    {"target": "bank-account", "rate": rate, "mix": mix, "nominal_quota_us": 60000}
    for rate, mix in ((8, "balanced"), (10, "write-heavy"), (10, "write-heavy"), (8, "balanced"))
)
ACCOUNT_CPU_SHADOW = {"target": "bank-account", "context": "after_first_minute", "strictly_above": 0.0}
GUARDED_HTTP_CHECK_SCOPE = "technical_guarded_http_source_check"
GUARDED_HTTP_CASES = tuple({**RISK_HTTP_CHECK_CASE, "target": target}
                           for target in ("bank-account", "bank-risk", "bank-transfer"))
GUARDED_HTTP_PROFILES = {
    "write-heavy": GUARDED_HTTP_CASES,
    "balanced": tuple({**case, "rate": 8, "mix": "balanced"} for case in GUARDED_HTTP_CASES),
}


def new_plan(*, reverse_order=False, application_faults=None, risk_pair=False, guarded_http_check=False,
             guarded_http_profile="write-heavy", independent_http_study=False, account_cpu_repeat=False,
             account_cpu_quota_us=None, account_cpu_nominal=False):
    require(not LOCK.exists() and not BATCH_LOCK.exists(), "An existing experiment owns the stack")
    no_observer()
    model = FrozenInference()
    http_chain = bool(application_faults and application_faults.get("http_chain"))
    require(not risk_pair or (http_chain and not reverse_order), "The Risk technical pair requires the HTTP chain and control first")
    require(not guarded_http_check or (http_chain and not risk_pair and not reverse_order),
            "The guarded HTTP check requires its own control-first pairs")
    require(guarded_http_profile == "write-heavy" or (guarded_http_check and guarded_http_profile in GUARDED_HTTP_PROFILES),
            "Select a supported profile for the guarded HTTP check")
    require(not independent_http_study or (http_chain and not risk_pair and not guarded_http_check and not reverse_order
            and application_faults.get("independent_analysis")), "Select the frozen independent HTTP analysis and fixed pair order")
    require(not account_cpu_repeat or (not application_faults and not reverse_order),
            "The Account CPU repeat uses its own fixed pair order")
    require(not account_cpu_nominal or (not application_faults and not reverse_order and not account_cpu_repeat),
            "The nominal Account CPU study uses its own fixed workload order")
    require(account_cpu_quota_us is None or (account_cpu_repeat and type(account_cpu_quota_us) is int
            and account_cpu_quota_us in ACCOUNT_CPU_QUOTAS), "Use a supported Account repeat quota")
    quota = ACCOUNT_CPU_CASE["quota_us"] if account_cpu_quota_us is None else account_cpu_quota_us
    training_images = model_binding()["images"]
    images = training_images
    host_profile = None
    if guarded_http_check:
        images = {name: row["image_id"] for name, row in stack_snapshot().items()}
        require({name for name in images.keys() | training_images.keys() if images.get(name) != training_images.get(name)}
                == {"bank-transfer"}, "Rebuild and recreate only bank-transfer before registering the guarded HTTP check")
    if independent_http_study:
        images = {name: row["image_id"] for name, row in stack_snapshot().items()}
        host_profile = independent_http.host_profile()
    if account_cpu_repeat or account_cpu_nominal:
        images = {name: row["image_id"] for name, row in stack_snapshot().items()}
    label = "live-validation-r2"
    if guarded_http_check:
        label = "live-guarded-http-check" if guarded_http_profile == "write-heavy" else "live-guarded-http-check-balanced"
    elif risk_pair:
        label = "live-risk-http-check"
    elif application_faults:
        label = "live-http-chain" if http_chain else "live-application-faults"
    if independent_http_study:
        label = "independent-http503"
    if account_cpu_repeat:
        label = "live-account-cpu-repeat" if quota == ACCOUNT_CPU_CASE["quota_us"] else f"live-account-cpu-{quota}"
    if account_cpu_nominal:
        label = "live-account-cpu-nominal"
    name = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + f"-{label}-" + uuid.uuid4().hex[:8]
    path = STUDIES / name
    path.mkdir(parents=True, exist_ok=False)
    used = set()
    for old in STUDIES.glob("*/session-*.json"):
        try:
            used.add(read(old)["seed"])
        except (OSError, ValueError, KeyError):
            pass
    if independent_http_study:
        for archived in (REPO / "experiments/runs").glob("*/manifest.json"):
            config = read(archived).get("config", {})
            if type(config.get("seed")) is int:
                used.add(config["seed"])
    spec = {"rate": 10, "mix": "write-heavy", "measurement_seconds": 210, "warmup_seconds": 102, "warmup_lead_in_seconds": 12,
            "comparison_window": {"start_seconds": 60, "duration_seconds": 90},
            "max_in_flight": 96, "minimum_throttled_periods": 5, "minimum_throttled_usec": 100000,
            "timing_tolerance_seconds": 4, "http_recovery_grace_seconds": 10,
            "nominal_control_p95_ms": {"bank-account": 1000, "bank-transfer": 1000}}
    def next_seed():
        seed = secrets.randbits(31)
        while seed in used:
            seed = secrets.randbits(31)
        used.add(seed)
        return seed

    cpu_cases = (
        ("bank-account", 8, "balanced", 60000, 20000, ("control", "treatment")),
        ("bank-transfer", 10, "write-heavy", 20000, 8000, ("treatment", "control")),
    )
    cases = [(dict(target=target, rate=rate, mix=mix, nominal_quota_us=nominal, quota_us=dose), order)
             for target, rate, mix, nominal, dose, order in cpu_cases]
    if account_cpu_repeat:
        spec["stable_faults"] = True
        if quota > ACCOUNT_CPU_CASE["quota_us"]:
            spec.update(accept_zero_cpu_pressure=True, minimum_throttled_periods=0, minimum_throttled_usec=0)
        case = {**ACCOUNT_CPU_CASE, "quota_us": quota}
        cases = [(case, order) for order in ACCOUNT_CPU_ORDERS]
    if account_cpu_nominal:
        spec.update(measurement_seconds=ACCOUNT_CPU_NOMINAL_SECONDS, constant_nominal_rate=True)
        cases = [(case, ("control",)) for case in ACCOUNT_CPU_NOMINAL_CASES]
    if application_faults:
        spec["max_in_flight"] = 32
        control_first, treatment_first = ("control", "treatment"), ("treatment", "control")
        if http_chain:
            first = {"target": "bank-account", "kind": "error", "scope": "transfer"}
            second = {"target": "bank-risk", "kind": "error", "scope": "transfer"}
        else:
            first = {"target": "bank-account", "kind": "delay", "delay_ms": 700}
            second = {"target": "bank-transfer", "kind": "error"}
        cases = [
            ({**first, "rate": 8, "mix": "balanced"}, control_first),
            ({**second, "rate": 10, "mix": "write-heavy"}, control_first),
            ({**first, "rate": 10, "mix": "write-heavy"}, treatment_first),
            ({**second, "rate": 8, "mix": "balanced"}, treatment_first),
        ]
        if risk_pair:
            cases = [(RISK_HTTP_CHECK_CASE, control_first)]
        if guarded_http_check:
            cases = [(case, control_first) for case in GUARDED_HTTP_PROFILES[guarded_http_profile]]
    schedule = ([dict(slot) for slot in independent_http.pairs()] if independent_http_study else
                [{"case": case, "conditions": order} for case, order in cases])
    rows = []
    repetitions = Counter()
    for slot in schedule:
        case, order = slot["case"], slot["conditions"]
        target = case["target"]
        repetitions[target] += 1
        repetition = repetitions[target]
        seed = next_seed()
        for condition in (order[::-1] if reverse_order else order):
            group = "nominal" if account_cpu_nominal else "pair"
            row = {"ordinal": len(rows) + 1, "pair_id": f"{target}-{group}-{repetition}", "seed": seed,
                   "condition": condition, "repetition": repetition, "case": case}
            if independent_http_study:
                row.update({name: slot[name] for name in ("round", "cell", "pair_id")})
            config = application_config(spec, row, name) if application_faults else cpu_study.config_for(spec, row, name)
            config["name"] = f"live-{row['ordinal']:02d}-{target}-{condition}"
            config_path = path / f"session-{row['ordinal']:03d}.json"
            atomic_json(config_path, config)
            rows.append({**row, "config_sha256": hashed(config_path), "request_plan_sha256": digest(build_plan(load_config(config_path))),
                         "preconditioning_sha256": preconditioning.register(path, row)})
    check = None
    if not application_faults:
        check = {"ordinal": 0, "pair_id": "startup-technical-control", "seed": next_seed(), "condition": "control", "repetition": 1,
                 "case": dict(rows[0]["case"])}
        check_spec = {**spec, "measurement_seconds": 100, "comparison_window": {"start_seconds": 30, "duration_seconds": 40}}
        check_config = cpu_study.config_for(check_spec, check, name)
        check_config["name"] = "live-startup-control"
        atomic_json(path / "session-000.json", check_config)
        check.update(config_sha256=hashed(path / "session-000.json"),
                     request_plan_sha256=digest(build_plan(load_config(path / "session-000.json"))),
                     preconditioning_sha256=preconditioning.register(path, check))
    sources = current_source()
    for relative in sources:
        copied = path / "sources" / relative
        copied.parent.mkdir(parents=True, exist_ok=True)
        copied.write_bytes((REPO / relative).read_bytes())
    protocol = {"schema": session_binding.SCHEMA, "created_at_utc": utc(), "scope": "engineering_development_pilot",
        "training_data": False, "model_refit": False, "threshold_refit": False, "identities": model.identities,
        "application_images": images, "protocol_revision": 2,
        "preconditioning": dict(preconditioning.POLICY), "startup_check": check, "observer_startup": OBSERVER_STARTUP,
        "sources": sources, "spec": spec, "rows": rows, "grace_seconds": 15,
        "estimated_minutes": [45, 60], "max_minutes": 90,
        "acceptance": {"window_count_per_session": 21, "arrival_replay_matches": True,
            "http_offline_matches": True, "minimum_counter_window_fraction": .95,
            "max_delivery_lag_seconds": 25, "max_wall_monotonic_drift_seconds": .5,
            "no_generation_reset_or_source_gap": True, "latency_screen_review_only": True,
            "detection_success_is_not_an_acceptance_gate": True},
        "next": "After technical acceptance, preregister repeated pairs/new seeds for performance evaluation; do not tune on this pilot.",
        "overhead_scope": "Observed CPU delta and sampled RSS of API/adapter/counter process, not causal overhead versus an observer-free baseline."}
    if application_faults:
        protocol.update(scope="independent_application_fault_validation", application_faults=application_faults,
                        estimated_minutes=[55, 85], max_minutes=120,
                        next="Evaluate the frozen trace ranking and alarm coverage separately on the new paired captures.")
    if guarded_http_check:
        transfer_source = "services/Bank.Transfer/Program.cs"
        protocol.update(scope=GUARDED_HTTP_CHECK_SCOPE, estimated_minutes=[45, 70],
                        transfer_source_sha256=hashed(REPO / transfer_source), http_source_policy=POLICY_VERSION,
                        guarded_http_profile=guarded_http_profile,
                        next="Verify three complete live candidates and compare paired-span loss against the original rule.")
    elif risk_pair:
        protocol.update(scope=RISK_HTTP_CHECK_SCOPE, estimated_minutes=[15, 25],
                        next="Inspect the Risk control, confirmed HTTP chain and recovery before broader validation.")
    elif http_chain:
        protocol["scope"] = "independent_multihop_http_source_validation"
    if independent_http_study:
        protocol.update(scope=independent_http.SCOPE, host_profile=host_profile, training_images=training_images,
                        http_source_policy=POLICY_VERSION, estimated_minutes=[180, 240], max_minutes=120,
                        next="Collect the fixed twelve matched pairs and run the sealed independent analyses.")
    if account_cpu_repeat:
        protocol.update(account_cpu_repeat=True, account_cpu_quota_us=quota, training_images=training_images,
                        next="Compare frozen alarm and Account counter behavior across two nominal/low-quota pairs.")
    if account_cpu_nominal:
        protocol.update(account_cpu_nominal=True, shadow_policy=ACCOUNT_CPU_SHADOW, training_images=training_images,
                        next="Assess nominal Account alarm windows, episodes and coverage in both workload profiles.")
        protocol["acceptance"]["window_count_per_session"] = ACCOUNT_CPU_NOMINAL_SECONDS // 10
    atomic_json(path / "protocol.json", protocol)
    atomic_json(path / "protocol-seal.json", {"protocol_sha256": hashed(path / "protocol.json")})
    atomic_json(path / "state.json", {"status": "planned", "sessions": [], "attempts": []})
    return str(path)


def application_config(spec, row, name):
    config = cpu_study.config_for(spec, {**row, "condition": "control"}, name)
    config.pop("cpu_target")
    config.update(purpose="live_application_fault_v1", comparison_condition=row["condition"])
    if "round" in row:
        config["partition"] = "test"
    if row["condition"] == "treatment":
        case = row["case"]
        fault = {**config["comparison_window"], "kind": case["kind"], "target": case["target"]}
        if "scope" in case:
            fault["scope"] = case["scope"]
        if case["kind"] == "delay":
            fault["delay_ms"] = case["delay_ms"]
        config["fault"] = fault
    return config


def continue_after_startup_failure(parent):
    """Bind the accepted captures and schedule only the untouched suffix and failed row."""
    parent = confined(parent)
    require(not LOCK.exists() and not BATCH_LOCK.exists() and not session_binding.GRANT.exists(), "An experiment owns the stack")
    no_observer()
    plan, old = read(parent / "protocol.json"), read(parent / "state.json")
    protocol_sha = hashed(parent / "protocol.json")
    require(protocol_sha == read(parent / "protocol-seal.json")["protocol_sha256"] and plan.get("protocol_revision") == 2,
            "Original protocol seal or revision differs")
    require(old["status"] == "failed" and old.get("active_phase") == "live_capture" and not process_alive(old["owner"]["pid"]),
            "Continuation requires an inactive failed live capture")
    failed = Path(old["active_run"]).resolve()
    require(failed.is_relative_to((REPO / "experiments/runs").resolve()), "Unexpected failed capture path")
    live = read(failed / "live/status.json")
    require(live["windows"] == 0 and live.get("error") == "Live observer missed the registered warmup lead-in"
            and read(failed / "manifest.json")["cleanup"]["passed"] and not cpu_study.unresolved(failed),
            "Only a clean zero-window startup failure can use this continuation")
    sources = current_source()
    permitted = {"ml_live/monitor.py", "ml_live/validation.py", "scripts/live_validation.py", "scripts/Collect-LiveValidation.ps1"}
    changes = {name for name in sources.keys() | plan["sources"].keys() if sources.get(name) != plan["sources"].get(name)}
    require(changes <= permitted and FrozenInference().identities == plan["identities"], "Workload, scoring or other runtime sources changed")
    prefix = old["sessions"]
    require(len(prefix) < len(plan["rows"]), "No unfinished session")
    require(read(failed / "manifest.json")["config"] == load_config(parent / f"session-{plan['rows'][len(prefix)]['ordinal']:03d}.json"),
            "Failed run does not match the next registered session")
    accepted = [old["startup_check"], *prefix]
    for registered, record in zip([plan["startup_check"], *plan["rows"]], accepted):
        require(record["ordinal"] == registered["ordinal"] and record["config_sha256"] == registered["config_sha256"] and record["audit"]["passed"],
                "Accepted prefix does not match the original plan")
        run = Path(record["run_path"])
        require(hashed(run / "seal.json") == record["capture_seal_sha256"], "Accepted capture seal differs")
        equivalent(audit_capture(run, plan), record["audit"])
        prep = record["preconditioning"]
        equivalent({"ordinal": record["ordinal"], **preconditioning.inspect(prep["run_path"])}, prep)
    name = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-live-cont-" + uuid.uuid4().hex[:8]
    path = STUDIES / name
    path.mkdir()
    for row in [plan["startup_check"], *plan["rows"]]:
        for prefix_name, key in (("session", "config_sha256"), ("preconditioning", "preconditioning_sha256")):
            file = parent / f"{prefix_name}-{row['ordinal']:03d}.json"
            require(hashed(file) == row[key], "Original configuration changed")
            shutil.copyfile(file, path / file.name)
    for relative in sources:
        copied = path / "sources" / relative
        copied.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / relative, copied)
    continuation = {"parent": str(parent), "protocol_sha256": protocol_sha, "state_sha256": hashed(parent / "state.json"),
                    "accepted_sessions": len(prefix), "excluded_run": str(failed), "excluded_seal_sha256": hashed(failed / "seal.json"),
                    "scope": "engineering continuity across observer startup revisions"}
    plan.update(created_at_utc=utc(), sources=sources, observer_startup=OBSERVER_STARTUP, continuation=continuation)
    atomic_json(path / "protocol.json", plan)
    atomic_json(path / "protocol-seal.json", {"protocol_sha256": hashed(path / "protocol.json")})
    save_state(path, {"status": "paused", "sessions": prefix, "startup_check": accepted[0],
                      "preconditioning": [r["preconditioning"] for r in accepted], "attempts": []})
    seal_state(path)
    return str(path)


def verify_plan(path):
    path = confined(path)
    plan = read(path / "protocol.json")
    require(plan["schema"] == session_binding.SCHEMA and hashed(path / "protocol.json") == read(path / "protocol-seal.json")["protocol_sha256"], "Protocol seal differs")
    require(plan["identities"] == FrozenInference().identities, "Frozen inference inputs differ")
    require(plan["sources"] == current_source(), "Runtime source changed; register a new protocol, preserving the old one")
    require(plan.get("protocol_revision") == 2 and plan.get("preconditioning") == preconditioning.POLICY,
            "This revision requires fixed preconditioning")
    application_faults = plan.get("application_faults")
    risk_pair = plan["scope"] == RISK_HTTP_CHECK_SCOPE
    guarded = plan["scope"] == GUARDED_HTTP_CHECK_SCOPE
    independent = plan["scope"] == independent_http.SCOPE
    account_repeat = plan.get("account_cpu_repeat", False)
    account_nominal = plan.get("account_cpu_nominal", False)
    expected_sessions = 24 if independent else 6 if guarded else 2 if risk_pair else 8 if application_faults else 4
    require(len(plan["rows"]) == expected_sessions
            and bool(plan["startup_check"]) != bool(application_faults), "Registered session inventory differs")
    if account_repeat:
        quota = plan.get("account_cpu_quota_us", ACCOUNT_CPU_CASE["quota_us"])
        require(type(quota) is int and quota in ACCOUNT_CPU_QUOTAS, "Registered Account quota is unsupported")
        case = {**ACCOUNT_CPU_CASE, "quota_us": quota}
        spec = plan["spec"]
        allow_zero = quota > ACCOUNT_CPU_CASE["quota_us"]
        minimum = (0, 0) if allow_zero else (5, 100000)
        expected_conditions = [condition for order in ACCOUNT_CPU_ORDERS for condition in order]
        require(plan["scope"] == "engineering_development_pilot" and not application_faults
                and spec.get("stable_faults") is True and spec.get("accept_zero_cpu_pressure", False) is allow_zero
                and (spec["minimum_throttled_periods"], spec["minimum_throttled_usec"]) == minimum
                and plan["startup_check"]["case"] == case
                and plan["startup_check"]["ordinal"] == 0 and plan["startup_check"]["condition"] == "control"
                and [row["condition"] for row in plan["rows"]] == expected_conditions
                and all(row["case"] == case for row in plan["rows"]),
                "Registered Account CPU repeat differs")
        for offset, order in enumerate(ACCOUNT_CPU_ORDERS):
            a, b = plan["rows"][offset * 2:offset * 2 + len(order)]
            require(a["pair_id"] == b["pair_id"] == f"bank-account-pair-{offset + 1}"
                    and a["repetition"] == b["repetition"] == offset + 1,
                    "Registered Account CPU pair differs")
        require(len({row["seed"] for row in plan["rows"]}) == len(ACCOUNT_CPU_ORDERS),
                "Account CPU repeats need separate seeds")
    if account_nominal:
        startup = plan["startup_check"]
        require(not account_repeat and not application_faults and plan["scope"] == "engineering_development_pilot"
                and plan["shadow_policy"] == ACCOUNT_CPU_SHADOW
                and plan["spec"]["constant_nominal_rate"] is True and not plan["spec"].get("stable_faults")
                and plan["spec"]["measurement_seconds"] == ACCOUNT_CPU_NOMINAL_SECONDS
                and plan["acceptance"]["window_count_per_session"] == ACCOUNT_CPU_NOMINAL_SECONDS // 10
                and (startup["ordinal"], startup["condition"], startup["case"]) == (0, "control", ACCOUNT_CPU_NOMINAL_CASES[0])
                and all((row["ordinal"], row["repetition"], row["condition"], row["pair_id"], row["case"])
                        == (i, i, "control", f"bank-account-nominal-{i}", case)
                        for i, (row, case) in enumerate(zip(plan["rows"], ACCOUNT_CPU_NOMINAL_CASES, strict=True), 1))
                and len({row["seed"] for row in [startup, *plan["rows"]]}) == len(plan["rows"]) + 1,
                "Registered nominal Account workload differs")
    if guarded:
        transfer_source = REPO / "services/Bank.Transfer/Program.cs"
        guarded_cases = GUARDED_HTTP_PROFILES.get(plan.get("guarded_http_profile", "write-heavy"))
        require(application_faults and application_faults.get("http_chain")
                and guarded_cases
                and plan["http_source_policy"] == POLICY_VERSION
                and plan["transfer_source_sha256"] == hashed(transfer_source)
                and [(row["case"], row["condition"]) for row in plan["rows"]]
                    == [(case, condition) for case in guarded_cases for condition in ("control", "treatment")],
                "Registered guarded HTTP check differs")
    if risk_pair:
        require(application_faults and application_faults.get("http_chain")
                and [row["condition"] for row in plan["rows"]] == ["control", "treatment"]
                and all(row["case"] == RISK_HTTP_CHECK_CASE for row in plan["rows"]), "Registered Risk pair differs")
    if independent:
        require(application_faults and application_faults.get("http_chain") and application_faults.get("independent_analysis")
                and plan["http_source_policy"] == POLICY_VERSION and plan["host_profile"]
                and independent_http.verify_rows(plan["rows"]), "Registered independent HTTP study differs")
    if application_faults:
        bindings = application_faults["bindings"]
        require(bindings and all((REPO.parent / name).resolve().is_relative_to(REPO.parent.resolve())
                    and hashed(REPO.parent / name) == value for name, value in bindings.items()),
                "Registered trace reference or evaluation source changed")
    capture_group = path.name
    if continuation := plan.get("continuation"):
        parent = confined(continuation["parent"])
        require(hashed(parent / "protocol.json") == continuation["protocol_sha256"]
                and hashed(parent / "state.json") == continuation["state_sha256"], "Original continuation evidence changed")
        if "archive_namespace" in continuation:
            require((independent or account_repeat or account_nominal) and continuation["archive_namespace"] == path.parent.name
                    and path.parent.name != path.name and (independent or path.name == parent.name),
                    "Continuation archive needs its registered namespace")
        if account_repeat or account_nominal:
            capture_group = parent.name
    for row in ([plan["startup_check"]] if plan["startup_check"] else []) + plan["rows"]:
        config = path / f"session-{row['ordinal']:03d}.json"
        require(hashed(config) == row["config_sha256"] and digest(build_plan(load_config(config))) == row["request_plan_sha256"], "Registered request plan differs")
        if application_faults:
            expected = application_config(plan["spec"], row, path.name)
            expected["name"] = f"live-{row['ordinal']:02d}-{row['case']['target']}-{row['condition']}"
            require(load_config(config) == expected, "Registered application intervention differs")
        elif account_repeat or account_nominal:
            spec = plan["spec"]
            if row["ordinal"] == 0:
                spec = {**spec, "measurement_seconds": 100, "comparison_window": {"start_seconds": 30, "duration_seconds": 40}}
            expected = cpu_study.config_for(spec, row, capture_group)
            expected["name"] = ("live-startup-control" if row["ordinal"] == 0
                                else f"live-{row['ordinal']:02d}-{row['case']['target']}-{row['condition']}")
            require(load_config(config) == expected, "Registered Account CPU configuration differs")
        prep = path / f"preconditioning-{row['ordinal']:03d}.json"
        require(hashed(prep) == row["preconditioning_sha256"] and load_config(prep) == preconditioning.config_for(row),
                "Registered preparation plan differs")
    if not account_nominal:
        for offset in range(0, len(plan["rows"]), 2):
            a, b = plan["rows"][offset:offset + 2]
            require(a["request_plan_sha256"] == b["request_plan_sha256"] and a["seed"] == b["seed"], "Paired request plans differ")
    return plan


def preflight(path, *, url=URL):
    path, plan = confined(path), verify_plan(path)
    require(not LOCK.exists() and not BATCH_LOCK.exists() and not session_binding.GRANT.exists(), "An active or interrupted experiment needs attention")
    no_observer()
    require(os.name == "nt" and os.environ.get("DOCKER_HOST", DOCKER_CONTEXT) == DOCKER_CONTEXT
            and command("docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}") == DOCKER_CONTEXT
            and command("docker", "info", "--format", "{{.OSType}} {{.CgroupVersion}}") == "linux 2",
            "Use the local Windows Docker Desktop Linux/cgroup-v2 engine")
    require(shutil.disk_usage(path).free >= 8 * 1024**3, "At least 8 GiB free disk is required")
    ensure_ready()
    health = http_json(url + "/health")
    require(health.get("live_validation_supported") and health["identities"] == plan["identities"], "Restart the ML API with combined-session support")
    require(database_state() == EXPECTED_DB, "Database fixture is not clean")
    cpu_study.legacy.check_images(stack_snapshot(), plan["application_images"])
    profile = independent_http.host_profile() if plan["scope"] == independent_http.SCOPE else None
    require(profile is None or profile == plan["host_profile"], "Registered host power or Docker resources changed")
    for target in sorted({row["case"]["target"] for row in plan["rows"]}):
        kernel_baseline(target)
    for control in CONTROL.glob("*-fault.json"):
        value = read(control)
        require(not value.get("fail") and value.get("delayMs", 0) == 0, "An application fault is active")
    clock = cpu_study.check_clock()
    require(clock["passed"], "Host/Docker clock check failed")
    result = {"checked_at_utc": utc(), "protocol_sha256": hashed(path / "protocol.json"), "traffic_started": False,
              "clock": clock, "database": database_state(), "stack": stack_snapshot(),
              "api_url": url, "api_instance_id": health["instance_id"], "paired_plans_equal": True}
    if profile is not None:
        result["host_profile"] = profile
    atomic_json(path / ("preflight-" + uuid.uuid4().hex[:8] + ".json"), result)
    return result


class LiveLease:
    def __init__(self, runner, lease=None):
        self.manifest = runner.manifest
        self.run = Path(self.manifest["run_path"])
        self.lease = lease if lease is not None else CpuLease(self.manifest)
        self.runner, self.observer = runner, None
        self.closed_live = False

    def start(self):
        self.lease.start()
        m, runner = self.manifest, self.runner
        token = secrets.token_hex(32)
        grant = {"run_path": str(self.run), "run_id": m["run_id"], "pid": os.getpid(),
                 "study_path": str(runner.study), "protocol_sha256": hashed(runner.study / "protocol.json"),
                 "api_instance_id": runner.health["instance_id"], "token": token,
                 "reference_start_unix_ns": str(m["measurement_start_unix_ns"]),
                 "capture_start_unix_ns": str(m["capture_start_unix_ns"]), "window_count": m["config"]["duration_seconds"] // 10,
                 "expires_unix_ns": str(m["measurement_end_unix_ns"] + 90 * 10**9),
                 "clock_check": runner.clock, "generations": runner.generations,
                 "archive_backfill": read(runner.study / "protocol.json").get("observer_startup") == OBSERVER_STARTUP}
        require(not session_binding.GRANT.exists(), "Another live session owns the permission file")
        atomic_json(session_binding.GRANT, grant)
        runner.save()
        with (self.run / "live-observer.log").open("xb") as log:
            self.observer = subprocess.Popen([sys.executable, "-X", "utf8", "-B", "scripts/live_monitor.py", "run",
                "--max-minutes", "10", "--grace-seconds", "15", "--url", runner.api_url, "--session-token", token], cwd=REPO,
                stdout=log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)

    @property
    def errors(self):
        errors = list(self.lease.errors)
        if self.observer and self.observer.poll() is not None and time.time_ns() < self.manifest["measurement_end_unix_ns"]:
            errors.append("Live observer stopped during capture; inspect live/status.json and live-observer.log")
        return errors

    def close(self):
        if self.closed_live:
            return
        self.closed_live = True
        try:
            self.lease.close()  # Release the intervention before closing the observer.
        finally:
            if self.observer and self.observer.poll() is None:
                complete = time.time_ns() >= self.manifest["measurement_end_unix_ns"]
                if not complete:
                    from ml_live.monitor import stop
                    stop()
                try:
                    self.observer.wait(timeout=25 if complete else 8)
                except subprocess.TimeoutExpired:
                    self.observer.kill()
                    self.observer.wait(timeout=5)
            if session_binding.GRANT.exists() and read(session_binding.GRANT).get("run_id") == self.manifest["run_id"]:
                session_binding.GRANT.unlink()


class LiveRunner(CpuRunner):
    def __init__(self, config, study, health, clock, *, api_url=URL):
        super().__init__(config)
        self.study, self.health, self.clock = study, health, clock
        self.api_url = api_url

    def prepare(self):
        super().prepare()
        from ml_live.docker_source import snapshot
        self.generations = snapshot()["generations"]
        require(all(self.generations[s].endswith(":" + self.manifest["stack_before"][s]["started_at"]) for s in SERVICES), "Generation check differs")

    def fault_lease(self):
        if self.config["purpose"] == "live_application_fault_v1":
            # The observer and API revalidate this owner while the fault file renews.
            return LiveLease(self, FaultLease(self.manifest, refresh_owner=False))
        return LiveLease(self)

    def finalize(self):
        journal = self.run / "live/input-journal.jsonl"
        if journal.exists():
            samples, rounds = [], 0
            for entry in lines(journal):
                if entry["kind"] == "cpu":
                    samples.extend(entry["samples"])
                    rounds += 1
            destination = self.run / cpu_counter_pilot.SAMPLES
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text("".join(json.dumps(r) + "\n" for r in samples), encoding="utf-8")
            atomic_json(self.run / cpu_counter_pilot.STATUS, {"completed_rounds": rounds, "services": sorted(SERVICES)})
        super().finalize()


def replay_capture(run):
    """Replay actual delivery order, including immutable close markers."""
    run = Path(run)
    metadata = read(run / "live/manifest.json")["session_binding"]
    requests = list(lines(run / "live/requests.jsonl"))
    responses = list(lines(run / "live/responses.jsonl"))
    has_http_source = any("http_source" in response for response in responses)
    stream = WindowStream(int(metadata["reference_start_unix_ns"]), int(metadata["capture_start_unix_ns"]),
                          metadata["generations"], retain_spans=has_http_source)
    inference, count, resources = FrozenInference(), 0, {}
    for entry in lines(run / "live/input-journal.jsonl"):
        kind = entry["kind"]
        if kind == "document":
            stream.feed_document(entry["signal"], entry["document"])
        elif kind == "cpu":
            stream.feed_cpu(entry["samples"])
        elif kind == "close":
            actual = stream.close(entry["window_index"])
            equivalent(actual, requests[count]["payload"])
            equivalent(inference.analyze(actual), responses[count]["response"])
            if "http_status_counts" in responses[count]:
                equivalent(stream.http_status_counts, responses[count]["http_status_counts"], "live_http_status_counts")
            if has_http_source:
                policy = responses[count].get("http_source_policy")
                require(policy in (None, LEGACY_POLICY_VERSION, POLICY_VERSION), "Unrecognized live HTTP source policy")
                equivalent(stream.http_source_evidence(guard_transfer=policy is not None,
                                                       exclude_conflicts=policy == POLICY_VERSION),
                           responses[count]["http_source"], "live_http_source")
            count += 1
        elif kind == "resources":
            for name, value in entry["processes"].items():
                if value.get("available"):
                    key = name + ":" + str(value["pid"]) + ":" + value["created_100ns"]
                    group = resources.setdefault(key, {"role": name, "first": value, "last": value, "max_sampled_rss_bytes": 0})
                    group["last"] = value
                    group["max_sampled_rss_bytes"] = max(group["max_sampled_rss_bytes"], value["working_set_bytes"])
    require(count == len(requests) == len(responses) == metadata["window_count"], "Incomplete live request/response journal")
    # A second reconstruction ignores arrival order and reads the independent
    # Collector archive. Any delayed/lost observation remains a visible mismatch.
    archived = WindowStream(int(metadata["reference_start_unix_ns"]), int(metadata["capture_start_unix_ns"]), metadata["generations"])
    events = []
    for signal in ("metrics", "traces"):
        for document in lines(run / f"raw/{signal}.otlp.jsonl"):
            events.extend((signal, row) for row in records(document, signal))
    events.sort(key=lambda item: WindowStream.event_time(*item))
    samples = list(lines(run / cpu_counter_pilot.SAMPLES))
    cursor = 0
    for index, request in enumerate(requests):
        asof = archived.origin + (index + 1) * 10**10
        while cursor < len(events) and WindowStream.event_time(*events[cursor]) <= asof:
            archived.feed(*events[cursor])
            cursor += 1
        archived.feed_cpu([r for r in samples if archived.origin + index * 10**10 <= r["observed_unix_ns"] < asof])
        equivalent(archived.close(index), request["payload"], "complete_collector_archive")
    return {"passed": True, "windows": count, "complete_archive_windows_matched": count, "statistics": dict(stream.stats),
            **({"http_source_windows_matched": count} if has_http_source else {}),
            "resources": [{"role": r["role"], "cpu_seconds": r["last"]["cpu_seconds"] - r["first"]["cpu_seconds"],
                           "observed_seconds": (int(r["last"]["observed_unix_ns"]) - int(r["first"]["observed_unix_ns"])) / 1e9,
                           "max_sampled_rss_bytes": r["max_sampled_rss_bytes"]} for r in resources.values()]}


def audit_capture(run, plan):
    run = Path(run)
    base = validate(run)
    manifest = read(run / "manifest.json")
    live_path = run / "live/status.json"
    require(live_path.is_file(), manifest.get("execution_error") or "Live observer did not write its status")
    live = read(live_path)
    require(live["status"] == "completed_session", "Live observer: " + (live.get("error") or live["status"]))
    config = manifest["config"]
    requests = list(lines(run / "requests.jsonl"))
    receipt_path = run / "labels/fault-receipt.json"
    receipt = read(receipt_path) if receipt_path.exists() else {}
    if plan.get("application_faults"):
        check_name = "application_fault"
        if config["fault"]:
            check = audit_http(config, manifest, requests, receipt)
        else:
            expected = build_plan(config)
            observed = sorted(requests, key=lambda row: row["seq"])
            passed = len(expected) == len(observed) and all(
                row["outcome"] == "http" and row["http_status"] == 200
                and all(row.get(key) == value for key, value in item.items())
                for item, row in zip(expected, observed))
            check = {"passed": passed, "http_status_counts": dict(Counter(str(r.get("http_status")) for r in requests)),
                     "errors": [] if passed else ["unexpected_control_request_or_response"]}
    else:
        check_name = "cpu"
        observation = read(run / "labels/cpu-observation.json")
        check = cpu_study.audit(config, manifest, requests, observation, receipt, plan["spec"])
        # Keep slow controls in the live pipeline assessment.
        check["errors"] = [e for e in check["errors"] if e != "normal_quota_control_latency_out_of_bounds"]
        check["passed"] = not check["errors"]
        check["latency_screen_review_only"] = True
    counters = cpu_counter_pilot.audit(run, manifest)
    replay = replay_capture(run)
    responses = list(lines(run / "live/responses.jsonl"))
    if plan["scope"] in (GUARDED_HTTP_CHECK_SCOPE, independent_http.SCOPE):
        require(replay.get("http_source_windows_matched") == len(responses)
                and all(r.get("http_source_policy") == plan["http_source_policy"] for r in responses),
                "Guarded HTTP evidence is missing from the live capture")
    lags = [r["window_delivery_lag_seconds"] for r in responses]
    events = list(lines(run / "live/events.jsonl"))
    disallowed = {"counter_frames_dropped", "counter_worker_timeout", "monitor_failed", "source_gap_or_invalid_line", "late_after_close", "cpu_window_invalid", "conflicting_duplicate"}
    issues = [e for e in events if e["kind"] in disallowed]
    count = manifest["config"]["duration_seconds"] // 10
    counter95 = all(v / count >= .95 for v in counters["usable_windows"].values())
    passed = (base["integrity_passed"] and base["quality_passed"] and base["status"] == "completed" and check["passed"]
              and counters["passed"] and counter95 and live["status"] == "completed_session" and live["epoch"] == 1
              and max(lags) <= 25 and not issues and not replay["statistics"].get("late_records", 0)
              and manifest.get("clock_elapsed_difference_ns", 10**12) <= .5e9)
    return {"passed": passed, "base": base, check_name: check, "counter": counters, "replay": replay,
            "live_status": live["status"], "issues": issues, "delivery_lag_seconds": {"min": min(lags), "p95": percentile(lags, .95), "max": max(lags)},
            "api_seconds_p95": percentile([r["api_seconds"] for r in responses], .95),
            "ml_decided_service_windows": sum(r["response"]["coverage"]["ml_decided_services"] for r in responses),
            "maximum_service_windows": count * 5,
            "signals": {name: sum(r["response"]["evidence"]["signals"][name] is True for r in responses)
                        for name in responses[0]["response"]["evidence"]["signals"]}}


def save_failed_http_logs(study, capture, manifest):
    start = utc(manifest["capture_start_unix_ns"])
    end = utc(manifest["capture_end_unix_ns"])
    destination = study / f"{capture.name}-services.log"
    with destination.open("xb") as log:
        try:
            result = subprocess.run(
                ["rtk", "proxy", *COMPOSE, "logs", "--no-color", "--timestamps",
                 "--since", start, "--until", end, "bank-account", "account-db", "bank-customer",
                 "bank-transfer", "bank-risk", "bank-gateway"],
                cwd=REPO, stdout=log, stderr=subprocess.STDOUT, timeout=30, check=False,
            )
            return {"file": destination.name, "exit_code": result.returncode, "since_utc": start, "until_utc": end}
        except (OSError, subprocess.TimeoutExpired) as error:
            return {"file": destination.name, "error": str(error), "since_utc": start, "until_utc": end}


def save_state(path, state):
    state["updated_at_utc"] = utc()
    atomic_json(path / "state.json", state)


def run_study(path, max_minutes=90, *, url=URL, max_pairs=None):
    path, plan = confined(path), verify_plan(path)
    state = read(path / "state.json")
    require(state["status"] in {"planned", "paused"}, "Only a new or clean paused pilot can run; failed attempts must be inspected")
    if state["status"] == "paused":
        inherited = plan.get("continuation", {}).get("accepted_sessions", 0)
        require(read(path / "state-seal.json")["state_sha256"] == hashed(path / "state.json")
                and (len(state["sessions"]) % 2 == 0 or len(state["sessions"]) == inherited), "Paused state is not a sealed accepted prefix")
        for registered, saved in zip(plan["rows"], state["sessions"]):
            require(saved["ordinal"] == registered["ordinal"] and saved["config_sha256"] == registered["config_sha256"]
                    and saved["audit"]["passed"] and hashed(Path(saved["run_path"]) / "seal.json") == saved["capture_seal_sha256"],
                    "Accepted prefix differs; do not resume")
        if state.get("startup_check"):
            check = state["startup_check"]
            require(check["audit"]["passed"] and hashed(Path(check["run_path"]) / "seal.json") == check["capture_seal_sha256"], "Startup check binding differs")
    else:
        require(not state["sessions"] and not state["attempts"], "Planned state already contains an attempt")
    require(20 <= max_minutes <= 120, "Budget must be 20..120 minutes")
    require(max_pairs is None or (type(max_pairs) is int and 1 <= max_pairs <= 12), "Pair budget must be 1..12")
    independent = plan["scope"] == independent_http.SCOPE
    archive_scope = path.parent if plan.get("continuation", {}).get("archive_namespace") else path
    checked = preflight(path, url=url)
    owner = {"kind": "live-validation", "pid": os.getpid(), "study_path": str(path)}
    with BATCH_LOCK.open("x", encoding="utf-8") as output:
        json.dump(owner, output)
    start = time.monotonic()
    session_offset = len(state["sessions"])
    (path / "stop-request.json").unlink(missing_ok=True)
    state.update(status="running", pause_reason=None, owner=owner)
    attempt = {"started_at_utc": utc(), "max_minutes": max_minutes}
    if max_pairs is not None:
        attempt["max_pairs"] = max_pairs
    state["attempts"].append(attempt)
    save_state(path, state)
    try:
        require(not LOCK.exists(), "A competing capture owns the stack")
        with keep_awake():
            startup = [plan["startup_check"]] if plan["startup_check"] and not state.get("startup_check") else []
            queue = startup + plan["rows"][len(state["sessions"]):]
            for row in queue:
                checking = row["ordinal"] == 0
                if checking or row is queue[0] or len(state["sessions"]) % 2 == 0:
                    if max_pairs is not None and len(state["sessions"]) - session_offset >= 2 * max_pairs:
                        state.update(status="paused", pause_reason="pair_limit")
                        break
                    reserve = 10 * 60 if checking else 22 * 60
                    if ((path / "stop-request.json").exists() or max_minutes * 60 - (time.monotonic() - start) < reserve
                            or shutil.disk_usage(path).free < 4 * 1024**3):
                        state.update(status="paused", pause_reason="operator_or_time_budget")
                        break
                no_observer()
                require(current_source() == plan["sources"], "Runtime source changed between captures; preserve the completed prefix")
                require(database_state() == EXPECTED_DB, "Database did not return to baseline")
                retained = isolate_spool(archive_scope, row["ordinal"])
                previous = stack_snapshot() if independent else None
                command(*COMPOSE, "restart", *sorted(SERVICES))
                ensure_ready()
                clock = cpu_study.check_clock()
                require(clock["passed"], "Clock check failed between captures")
                before = stack_snapshot()
                cpu_study.legacy.check_images(before, plan["application_images"])
                if independent:
                    require(all(before[name]["started_at"] != previous[name]["started_at"] for name in SERVICES),
                            "An application process was not restarted for this capture")
                    require(independent_http.host_profile() == plan["host_profile"], "Registered host profile changed")
                kernel_baseline(row["case"]["target"])
                preparation = preconditioning.execute(path, row, state)
                require(before == stack_snapshot(), "Application generation changed during preparation")
                kernel_baseline(row["case"]["target"])
                clock = cpu_study.check_clock()
                require(clock["passed"], "Clock check failed after preparation")
                health = http_json(url + "/health")
                require(health["instance_id"] == checked["api_instance_id"], "API restarted during the registered pilot")
                runner = LiveRunner(path / f"session-{row['ordinal']:03d}.json", path, health, clock, api_url=url)
                state["active_run"] = str(runner.run)
                state["active_phase"] = "startup_check" if checking else "live_capture"
                save_state(path, state)
                print(json.dumps({"starting": "startup_check" if checking else row["ordinal"], "total": len(plan["rows"]),
                                  "condition": row["condition"], "target": row["case"]["target"],
                                  "intervention": row["case"].get("kind", "cpu_quota")}), flush=True)
                capture, _ = runner.run_session()
                audit = audit_capture(capture, plan)
                manifest = read(capture / "manifest.json")
                require(before == stack_snapshot() == manifest["stack_before"], "Stack generation changed during capture")
                if independent:
                    require(independent_http.host_profile() == plan["host_profile"], "Registered host profile changed during capture")
                kernel_baseline(row["case"]["target"])
                require(database_state() == EXPECTED_DB, "Database cleanup differs")
                record = {**row, "run_path": str(capture), "capture_seal_sha256": hashed(capture / "seal.json"), "audit": audit,
                          "retained_archive": retained, "database_after": database_state(), "clock": clock, "preconditioning": preparation}
                if plan["scope"] in (GUARDED_HTTP_CHECK_SCOPE, independent_http.SCOPE) and not audit["application_fault"]["passed"]:
                    try:
                        record["service_log_capture"] = save_failed_http_logs(path, capture, manifest)
                    except OSError as error:
                        record["service_log_capture"] = {"error": str(error)}
                    http = audit["application_fault"]
                    print(json.dumps({"failed_http": record["service_log_capture"], "errors": http["errors"],
                                      "status_counts": http.get("all_http_status_counts", http.get("http_status_counts")),
                                      "invalid_requests": http.get("invalid_request_sequences", [])[:10]}), flush=True)
                if checking:
                    state["startup_check"] = record
                else:
                    state["sessions"].append(record)
                state.pop("active_run", None)
                state.pop("active_phase", None)
                save_state(path, state)
                print(json.dumps({"finished": row["ordinal"], "passed": audit["passed"], "lag": audit["delivery_lag_seconds"]}), flush=True)
                require(audit["passed"], "Technical acceptance failed; attempts are preserved without automatic retry")
                if checking:
                    print("Kisa baslangic kontrolu gecti. Planli olcum oturumlari devam ediyor.", flush=True)
            else:
                state["status"] = "completed"
    except BaseException as error:
        state.update(status="interrupted" if isinstance(error, KeyboardInterrupt) else "failed", error=str(error) or type(error).__name__)
        raise
    finally:
        save_state(path, state)
        unresolved = state.get("active_run") and cpu_study.unresolved(state["active_run"])
        if not LOCK.exists() and not unresolved and not session_binding.GRANT.exists():
            require(read(BATCH_LOCK) == owner, "Pilot lock ownership changed")
            BATCH_LOCK.unlink()
        if state["status"] in {"completed", "paused"}:
            seal_state(path)
    return {"study": str(path), "status": state["status"], "sessions": len(state["sessions"])}


def seal_state(path):
    atomic_json(path / "state-seal.json", {"state_sha256": hashed(path / "state.json"),
                "protocol_sha256": hashed(path / "protocol.json")})


def recover(path):
    """Clean up a dead owner; never promote or silently repeat its capture."""
    from experiments.cpu_quota import restore
    from experiments.engine import recover as recover_run
    path = confined(path)
    state = read(path / "state.json")
    owner = state["owner"]
    require(owner["kind"] == "live-validation" and Path(owner["study_path"]).resolve() == path
            and not process_alive(owner["pid"]), "Recovery requires a dead matching pilot owner")
    require(not BATCH_LOCK.exists() or read(BATCH_LOCK) == owner, "Another package owns the stack")
    no_observer()
    active = state.get("active_run")
    if active:
        run = Path(active).resolve()
        require(run.is_relative_to((REPO / "experiments/runs").resolve()), "Unexpected capture path")
        worker = run / "labels/cpu-worker-owner.json"
        require(not worker.exists() or not process_alive(read(worker)["pid"]), "Quota worker is still finishing cleanup")
        journal = run / "labels/cpu-journal.json"
        if journal.exists() and not read(journal)["restored"]:
            result = restore(read(journal))
            atomic_json(path / ("recovery-quota-" + uuid.uuid4().hex[:8] + ".json"), result)
        if LOCK.exists():
            require(read(LOCK)["pid"] == owner["pid"] and Path(read(LOCK)["run_path"]).resolve() == run, "Another capture owns the lock")
            recover_run(run)
        state.setdefault("excluded_attempts", []).append({"run_path": str(run), "reason": "interrupted or technically unaccepted; not promoted by recovery"})
        state.pop("active_run", None)
    require(not LOCK.exists(), "Capture lock still needs recovery")
    if session_binding.GRANT.exists():
        grant = read(session_binding.GRANT)
        require(grant["pid"] == owner["pid"] and Path(grant["study_path"]).resolve() == path, "Another session owns the live permission")
        session_binding.GRANT.unlink()
    for target in ("bank-account", "bank-transfer"):
        kernel_baseline(target)
    require(database_state() == EXPECTED_DB, "Database cleanup differs")
    if BATCH_LOCK.exists():
        BATCH_LOCK.unlink()
    state.update(status="interrupted", error="Recovered dead pilot; inspect preserved attempts before registering a replacement")
    save_state(path, state)
    seal_state(path)
    return {"status": state["status"], "study": str(path), "environment_clean": True}


def review(path):
    path, plan = confined(path), verify_plan(path)
    state = read(path / "state.json")
    require(state["status"] == "completed" and len(state["sessions"]) == len(plan["rows"]), "A complete session inventory is required")
    require(read(path / "state-seal.json")["state_sha256"] == hashed(path / "state.json"), "State seal differs")
    startup = []
    if plan["startup_check"]:
        require(state.get("startup_check", {}).get("audit", {}).get("passed"), "The startup check did not pass")
        startup.append(state["startup_check"])
    results = []
    for row in startup + state["sessions"]:
        run = Path(row["run_path"])
        require(hashed(run / "seal.json") == row["capture_seal_sha256"], "Capture binding differs")
        require(read(run / "manifest.json")["config"] == load_config(path / f"session-{row['ordinal']:03d}.json"), "Capture config differs")
        preparation = {"ordinal": row["ordinal"], **preconditioning.inspect(row["preconditioning"]["run_path"])}
        equivalent(preparation, row["preconditioning"])
        require(preparation["passed"], "A preparation capture failed")
        audit = audit_capture(run, plan)
        equivalent(audit, row["audit"])
        results.append({"ordinal": row["ordinal"], "condition": row["condition"], "target": row["case"]["target"], **audit})
    output = path / "review.json"
    require(not output.exists(), "Review already exists; preserve it")
    scope = plan["scope"] if plan.get("application_faults") else "engineering_development_pilot_not_final_model_evaluation"
    atomic_json(output, {"scope": scope, "passed": all(r["passed"] for r in results),
                "startup_check": results[0] if startup else None, "sessions": results[len(startup):],
                "preconditioning_captures": len(results),
                "continuation": plan.get("continuation"),
                "protocol_sha256": hashed(path / "protocol.json"), "state_sha256": hashed(path / "state.json")})
    atomic_json(path / "review-seal.json", {"review_sha256": hashed(output)})
    return str(output)
