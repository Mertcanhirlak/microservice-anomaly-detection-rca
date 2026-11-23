"""Sealed r2 matched pilot using the unchanged capture engine and HTTP audits."""
from collections import Counter, defaultdict
from pathlib import Path
import copy
import os
import random
import time
import uuid
import zipfile

from experiments import collection_campaign as legacy
from experiments.archive import read_jsonl
from experiments.engine import Runner, command, recover, source_snapshot, stack_snapshot, utc, validate
from experiments.fault_study import EXPECTED_DB, database_state
from experiments.fault_quality import iso_ns
from experiments.healthy_repeats import ensure_ready, host_context
from experiments.protocol import ARCHIVE, REPO, RUNS, CONTROL, LOCK, SERVICES, atomic_json, build_plan, digest, load_config
from ml_models import two_day_inputs as shared
from ml_models import two_day_study as models

read, require, file_hash = legacy.read, legacy.require, legacy.file_hash
BATCH_LOCK = CONTROL / "fault-study.lock"
STUDIES = REPO / "experiments/studies"
OUTPUTS = REPO / "datasets/collections"
SPEC = REPO / "experiments/designs/matched-r2-pilot-v1.json"
FOLLOWUP_SPEC = REPO / "experiments/designs/matched-r2-followup-v1.json"
FOLLOWUP = "r2-followup"
BUNDLE = models.MODELS / "20261102-v2-two-day-r2"
ADDITIONS = {"experiments/matched_pilot.py", "experiments/designs/matched-r2-pilot-v1.json",
    "scripts/matched_pilot.py", "ml_models/matched_pilot_evaluation.py",
    "experiments/tests/test_matched_pilot.py", "ml_models/tests/test_matched_pilot_evaluation.py",
    "experiments/designs/matched-r2-followup-v1.json", "scripts/Collect-R2Followup.ps1",
    "experiments/tests/test_matched_followup.py", "experiments/cpu_quota.py",
    "experiments/cpu_study.py", "experiments/designs/cpu-quota-study-v1.json",
    "experiments/tests/test_cpu_study.py", "ml_models/cpu_study_evaluation.py",
    "scripts/cpu_study.py", "scripts/Collect-CpuStudy.ps1", "experiments/cpu_counter_pilot.py", "experiments/healthy_quota.py",
    "experiments/capacity_check.py", "experiments/host_observation.py"}
# The lead-in and CPU lease/receipt branches are opt-in for registered profiles.
REVIEWED_SOURCE = {
    "experiments/protocol.py": "6012bf127f20b50d0c3819f05cf1ad2dbe2fd76c11bc9f6f869b3fd99211f2d6",
    "experiments/engine.py": "4c734e75db805c0c890bcfc2190c191143341eab2c5682ba5cebedd89cacf532",
    "ml_data/prepare.py": "04d4d87e4a392d501049e196f4b1fdac8afd7f88abfd5be46bb3dd9c971486df",
    "scripts/Assert-ExperimentIdle.ps1": "9729d3bb73b6ffaae86954b49cbefda24ef29a300e67f1471f09fdc64f5903ed",
}


def validate_spec(spec):
    require(spec["schema"] == "bank-matched-r2-pilot-design/1.0" and spec["partition"] == "development_only", "Pilot role/schema differs")
    require((spec["warmup_seconds"], spec["measurement_seconds"], spec["comparison_window"], spec["recovery_seconds"]) ==
        (90, 120, {"start_seconds": 30, "duration_seconds": 30}, 60), "Pilot timing is fixed")
    expected = [("account-delay-250", 10, "balanced", {"kind": "delay", "target": "bank-account", "delay_ms": 250}),
        ("transfer-error", 10, "write-heavy", {"kind": "error", "target": "bank-transfer"}),
        ("transfer-delay-700", 4, "write-heavy", {"kind": "delay", "target": "bank-transfer", "delay_ms": 700})]
    followup = spec.get("profile") == FOLLOWUP
    require(spec.get("profile") in (None, FOLLOWUP), "Unknown collection profile")
    if followup:
        expected = expected[:2]
        require(spec["repetitions"] == [1, 2] and spec["archive_check_seconds"] == 60, "Follow-up repetitions or archive check differ")
        require(spec.get("warmup_lead_in_seconds", 0) in (0, 12), "Follow-up warmup lead-in differs")
    else:
        require(spec["independent_repetitions_per_case"] == 1, "Pilot repetition count differs")
    require([(c["scenario"], c["rps"], c["mix"], c["fault"]) for c in spec["cases"]] == expected
        and len({c["id"] for c in spec["cases"]}) == len(expected), "Pilot cases differ")
    require(not spec["final_blind_test"] and not spec["research_sufficiency_claimed"], "Pilot scope differs")
    require(spec["max_in_flight"] == 32 and spec["max_dispatch_lag_ms"] == 250, "Dispatch contract differs")
    return spec


def design(spec, seed):
    validate_spec(spec)
    require(type(seed) is int and 0 <= seed < 2**31, "Invalid seed")
    rng = random.Random(seed)
    cases = copy.deepcopy(spec["cases"])
    followup = spec.get("profile") == FOLLOWUP
    if followup:
        cases = [case for case, repetitions in zip(cases, spec["repetitions"]) for _ in range(repetitions)]
    else:
        rng.shuffle(cases)
    rows, used = [], set()
    for index, case in enumerate(cases):
        pair_seed = rng.randrange(2**31)
        require(pair_seed not in used, "Duplicate pilot workload seed")
        used.add(pair_seed)
        order = ["control", "treatment"]
        if followup and index == 2:
            order = [rows[-1]["condition"], rows[-2]["condition"]]
        else:
            rng.shuffle(order)
        for condition in order:
            rows.append({"ordinal": len(rows) + 1, "case": case, "seed": pair_seed, "condition": condition,
                "role": "development_only", "paired_scenario": case["scenario"],
                "scenario": "healthy" if condition == "control" else case["scenario"],
                "traffic_pattern": str(case["rps"]), "pair_id": f"{case['id']}-pair-{index+1}" if followup else case["id"]})
    return rows


def config_for(spec, row, name):
    from experiments.collection_design import MIXES
    case = row["case"]
    followup = spec.get("profile") == FOLLOWUP
    prefix = "r2followup" if followup else "r2pilot"
    config = {"schema": "bank-experiment/1.0", "name": f"{prefix}-{row['ordinal']:02d}-{row['condition']}-{case['scenario']}",
        "seed": row["seed"], "warmup_seconds": spec["warmup_seconds"], "duration_seconds": spec["measurement_seconds"],
        "max_in_flight": spec["max_in_flight"], "max_dispatch_lag_ms": spec["max_dispatch_lag_ms"],
        "mix": MIXES[case["mix"]], "arrival_process": "jittered",
        "traffic": [{"start_seconds": 0, "end_seconds": spec["measurement_seconds"], "rps": case["rps"]}],
        "fault": {**case["fault"], **spec["comparison_window"]} if row["condition"] == "treatment" else None,
        "partition": "development_only", "purpose": "matched_r2_followup_v1" if followup else "matched_r2_technical_development_pilot_v1",
        "lifecycle_group": f"{name}:capture-{row['ordinal']:02d}", "lifecycle_condition": "fresh",
        "workload_family": str(case["rps"]), "workload_mix": case["mix"],
        "comparison_group": name + ":" + row["pair_id"], "comparison_condition": row["condition"],
        "comparison_window": spec["comparison_window"]}
    lead_in = spec.get("warmup_lead_in_seconds", 0)
    if lead_in:
        config["warmup_lead_in_seconds"] = lead_in
        config["warmup_seconds"] += lead_in
    return config


def archive_check(spec, seed, name):
    case = spec["cases"][1]
    row = {"ordinal": 0, "case": case, "seed": seed ^ 0x22D3AC19, "condition": "control",
        "role": "development_only", "scenario": "healthy", "traffic_pattern": str(case["rps"])}
    config = config_for(spec, {**row, "pair_id": "archive-check"}, name)
    for key in ("comparison_group", "comparison_condition", "comparison_window"):
        config.pop(key)
    duration = spec["archive_check_seconds"]
    config.update(name="r2followup-archive-check", duration_seconds=duration,
        purpose="r2_followup_archive_check_only", traffic=[{"start_seconds": 0, "end_seconds": duration, "rps": case["rps"]}])
    return row, config


def pilot_path(path):
    return shared.confined(path, STUDIES)


def model_binding():
    verified = models.verify_bundle(BUNDLE)
    require(verified["mode"] == "joint", "Pilot must bind the r2 joint bundle")
    record = read(BUNDLE / "manifest.json")
    require(record["source_sha256"] == models.source_hashes(), "Frozen fitting/scoring sources changed")
    require(models.environment() == record["runtime"], "Frozen Python/package runtime changed")
    models.protect_history()
    roster = read(shared.DEFAULT_INPUTS / "selection.json")["sessions"]
    starts, intervals = set(), []
    for row in roster:
        doc = read(Path(row["run_path"]) / "manifest.json")
        starts.update((s, doc["stack_before"][s]["started_at"]) for s in SERVICES)
        intervals.append([doc["capture_start_unix_ns"], doc["capture_end_unix_ns"]])
    return {"bundle": str(BUNDLE.resolve()), "manifest_sha256": file_hash(BUNDLE / "manifest.json"),
        "frozen_at_utc": record["frozen_at_utc"], "source_sha256": record["source_sha256"],
        "images": read(shared.DAY2 / "state.json")["stack_images"],
        "training_processes": [list(v) for v in sorted(starts)], "training_capture_intervals": intervals,
        "scored_as": "exploratory technical development pilot, not final blind test"}


def create(seed=None, followup=False):
    require(not LOCK.exists() and not BATCH_LOCK.exists(), "Environment is owned")
    spec = validate_spec(read(FOLLOWUP_SPEC if followup else SPEC))
    seed = int.from_bytes(os.urandom(4), "big") % 2**31 if seed is None else seed
    binding = model_binding()
    label = "matched-r2-followup" if followup else "matched-r2-pilot"
    name = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + label + "-" + uuid.uuid4().hex[:8]
    path = STUDIES / name
    path.mkdir(parents=True, exist_ok=False)
    atomic_json(path / "design-spec.json", spec)
    rows, hashes = design(spec, seed), {}
    for row in rows:
        p = path / f"session-{row['ordinal']:03d}.json"
        atomic_json(p, config_for(spec, row, name))
        require(load_config(p) == config_for(spec, row, name), "Normalized config differs")
        hashes[str(row["ordinal"])] = digest(build_plan(load_config(p)))
    snapshot = source_snapshot(path / "pilot-sources.zip")
    prior = read(shared.DEFAULT_INPUTS / "source-bindings.json")["offline_source"]["files_sha256"]
    changed = {n: snapshot["files_sha256"].get(n) for n, h in prior.items() if snapshot["files_sha256"].get(n) != h}
    require(all(n in REVIEWED_SOURCE and REVIEWED_SOURCE[n] == h for n, h in changed.items()), "Existing capture or model source was modified")
    added = set(snapshot["files_sha256"]) - set(prior)
    require(added <= ADDITIONS, "Unreviewed runtime source addition")
    plan = {"schema": "bank-matched-r2-pilot/1.0", "status": "planned", "created_at_utc": utc(),
        "seed": seed, "design": rows, "request_plan_sha256": hashes, "source": snapshot,
        "source_additions": sorted(added), "runtime": legacy.runtime(), "frozen_model": binding,
        "limits": {"min_free_bytes": 10 * legacy.GIB, "max_growth_bytes": 4 * legacy.GIB},
        "expected": {"sessions": 6, "pairs": 3, "traffic_seconds": 1260,
            "measured_requests": 5760, "all_requests_with_warmup": 10080,
            "negative_system_windows_per_method": 45, "positive_system_windows_per_method": 9,
            "recovery_windows_per_method": 18, "predictions": 1440},
        "final_blind_test": False, "model_refit": False, "performance_gate": False}
    if changed:
        plan["reviewed_source_changes"] = {n: {"before": prior[n], "after": h} for n, h in changed.items()}
    if followup:
        _, config = archive_check(spec, seed, name)
        atomic_json(path / "session-000.json", config)
        plan["profile"] = FOLLOWUP
        preflight_plan = build_plan(config)
        plan["archive_check_plan_sha256"] = digest(preflight_plan)
        lead_in = spec.get("warmup_lead_in_seconds", 0)
        plan["expected"].update(measured_requests=7200, all_requests_with_warmup=12600 + 3 * lead_in,
            traffic_seconds=1260 + 6 * lead_in, archive_check_traffic_seconds=150 + lead_in,
            archive_check_total_requests=len(preflight_plan))
    atomic_json(path / "pilot.json", plan)
    atomic_json(path / "plan-seal.json", {"files_sha256": {p.name: file_hash(p) for p in path.iterdir() if p.is_file()}})
    verify_plan(path)
    return path


def verify_plan(path, live_model=False):
    path = pilot_path(path)
    plan, spec = read(path / "pilot.json"), validate_spec(read(path / "design-spec.json"))
    require(plan["schema"] == "bank-matched-r2-pilot/1.0" and plan["design"] == design(spec, plan["seed"]), "Pilot recipe changed")
    hashes = read(path / "plan-seal.json")["files_sha256"]
    followup = spec.get("profile") == FOLLOWUP
    require(plan.get("profile") == spec.get("profile"), "Plan profile differs")
    expected_files = {"pilot.json", "design-spec.json", "pilot-sources.zip", *[f"session-{n:03d}.json" for n in range(1, 7)]}
    if followup:
        expected_files.add("session-000.json")
    require(set(hashes) == expected_files, "Plan inventory differs")
    require(all(file_hash(shared.confined(path / n, path)) == h for n, h in hashes.items()), "Plan checksum mismatch")
    with zipfile.ZipFile(path / "pilot-sources.zip") as archive:
        require(archive.testzip() is None and set(archive.namelist()) == set(plan["source"]["files_sha256"]), "Source archive inventory differs")
        import hashlib
        require(all(hashlib.sha256(archive.read(n)).hexdigest() == h for n, h in plan["source"]["files_sha256"].items()), "Archived source mismatch")
    workload_hashes = defaultdict(list)
    for row in plan["design"]:
        config = load_config(path / f"session-{row['ordinal']:03d}.json")
        require(config == config_for(spec, row, path.name), "Pilot config differs")
        checksum = digest(build_plan(config))
        require(checksum == plan["request_plan_sha256"][str(row["ordinal"])], "Pilot workload changed")
        workload_hashes[row["pair_id"]].append(checksum)
    require(len(workload_hashes) == 3 and all(len(v) == 2 and v[0] == v[1] for v in workload_hashes.values()) and len({v[0] for v in workload_hashes.values()}) == 3, "Matched workload pairing differs")
    if followup:
        _, config = archive_check(spec, plan["seed"], path.name)
        require(load_config(path / "session-000.json") == config and digest(build_plan(config)) == plan["archive_check_plan_sha256"],
            "Archive check configuration differs")
    if live_model:
        require(model_binding() == plan["frozen_model"], "Frozen model/provenance binding changed")
    return plan


def save_state(path, state):
    state["updated_at_utc"] = utc()
    atomic_json(path / "collection.json", state)
    files = {"collection.json"}
    for row in capture_rows(state):
        files.update(f"{kind}-{row['ordinal']:03d}.json" for kind in ("context-before", "context-after", "technical-quality"))
    atomic_json(path / "collection-seal.json", {"files_sha256": {n: file_hash(path / n) for n in sorted(files)}})


def capture_rows(state):
    return ([state["archive_check"]] if state.get("archive_check") else []) + state["sessions"]


def verify_collection(path, deep=True):
    path = pilot_path(path)
    plan, state = verify_plan(path), read(path / "collection.json")
    require(state["status"] in {"paused", "completed", "failed", "interrupted"}, "Collection is still running")
    hashes = read(path / "collection-seal.json")["files_sha256"]
    rows = capture_rows(state)
    expected = {"collection.json"} | {f"{kind}-{r['ordinal']:03d}.json" for r in rows for kind in ("context-before", "context-after", "technical-quality")}
    require(set(hashes) == expected and all(file_hash(shared.confined(path / n, path)) == h for n, h in hashes.items()), "Collection metadata checksum mismatch")
    require(state["plan_sha256"] == file_hash(path / "pilot.json") and len(state["sessions"]) <= 6, "Collection plan binding differs")
    followup = plan.get("profile") == FOLLOWUP
    if state.get("archive_check"):
        require(followup, "Unexpected archive check")
        spec = read(path / "design-spec.json")
        expected_check, _ = archive_check(spec, plan["seed"], path.name)
        expected_rows = [expected_check] + plan["design"]
    else:
        expected_rows = plan["design"]
    require(not followup or not state["sessions"] or state.get("archive_check", {}).get("passed"), "Follow-up started without a passed archive check")
    last_end, seen = 0, set()
    for expected, row in zip(expected_rows, rows):
        require(all(row[k] == v for k, v in expected.items()), "Collection row differs from planned order")
        run = shared.confined(row["run_path"], RUNS)
        require(file_hash(run / "manifest.json") == row["manifest_sha256"] and file_hash(run / "seal.json") == row["seal_sha256"], "Capture binding changed")
        doc = read(run / "manifest.json")
        require(doc["config"] == load_config(path / f"session-{row['ordinal']:03d}.json") and doc["source"]["fingerprint"] == plan["source"]["fingerprint"], "Capture config/source differs")
        if followup:
            require(Path(row["retained_archive"]) == retention_path(path, row["ordinal"]), "Archived spool location differs")
        require(doc["capture_start_unix_ns"] >= last_end, "Pilot capture intervals overlap")
        require(doc["capture_start_unix_ns"] > iso_ns(plan["frozen_model"]["frozen_at_utc"]), "Pilot capture predates model freeze")
        require(all(doc["capture_end_unix_ns"] <= a or doc["capture_start_unix_ns"] >= b for a, b in plan["frozen_model"]["training_capture_intervals"]), "Pilot overlaps training data")
        last_end = doc["capture_end_unix_ns"]
        before, after = (read(path / f"context-{when}-{row['ordinal']:03d}.json")["stack"] for when in ("before", "after"))
        continuity = before == after == doc["stack_before"] and {s: v["image_id"] for s, v in before.items()} == plan["frozen_model"]["images"]
        new_processes = {(s, before[s]["started_at"]) for s in SERVICES}
        require(not new_processes & seen and not new_processes & {tuple(v) for v in plan["frozen_model"]["training_processes"]}, "Process lifecycle reused")
        seen |= new_processes
        if deep:
            result = validate(run)
            specific = legacy.audit_session(doc["config"], doc, read_jsonl(run / "requests.jsonl"),
                read(run / "labels/fault-receipt.json") if doc["config"]["fault"] else None)
            require(specific == read(path / f"technical-quality-{row['ordinal']:03d}.json"), "HTTP/receipt audit changed")
            require(row["passed"] == (result["status"] == "completed" and result["quality_passed"] and specific["passed"] and continuity and row["database_after"] == EXPECTED_DB), "Saved technical admission differs")
    if state["status"] in {"paused", "completed"}:
        require(all(r["passed"] for r in state["sessions"]) and len(state["sessions"]) % 2 == 0 and not state.get("active_run_path"), "Only a complete clean pair prefix can pause")
    require(state["status"] != "completed" or len(state["sessions"]) == 6, "Completed pilot lacks sessions")
    return {"passed": True, "status": state["status"], "accepted_sessions": sum(r["passed"] for r in state["sessions"]),
        "planned_sessions": 6, "ready_for_processing": state["status"] == "completed"}


def status(path):
    path = pilot_path(path)
    state = read(path / "collection.json") if (path / "collection.json").exists() else {"status": "planned", "sessions": []}
    return {"pilot": str(path), "status": state["status"], "accepted_sessions": sum(r["passed"] for r in state["sessions"]),
        "planned_sessions": 6, "pause_reason": state.get("pause_reason"), "error": state.get("error"),
        "active_run_path": state.get("active_run_path"), "stop_requested": (path / "stop-request.json").exists(),
        "archive_check_passed": state.get("archive_check", {}).get("passed")}


def stop(path):
    path = pilot_path(path)
    require(read(path / "collection.json")["status"] == "running", "No running pilot")
    atomic_json(path / "stop-request.json", {"requested_at_utc": utc()})
    return {"stop_requested": True, "boundary": "finish the current matched pair"}


def retention_path(path, ordinal):
    return ARCHIVE / "_retained" / f"{path.name}-{ordinal:03d}"


def isolate_spool(path, ordinal):
    """Stop the only archive writer while preserving the original signal directories."""
    archive = ARCHIVE.absolute()
    retained = retention_path(path, ordinal).absolute()
    require(archive.is_dir() and archive.resolve() == archive, "Unexpected archive root")
    require(retained.resolve() == retained and retained.is_relative_to(archive), "Unexpected archive retention directory")
    sources = [archive / signal for signal in ("traces", "metrics")]
    for source in sources:
        require(source.resolve() == source and (not source.exists() or source.is_dir()), "Unexpected telemetry spool directory")
    retained.mkdir(parents=True, exist_ok=False)
    compose = ("docker", "compose", "-f", "compose.microservices.yml")
    command(*compose, "stop", "-t", "15", "otel-collector")
    try:
        require(not command(*compose, "ps", "-q", "otel-collector"), "Collector still owns the archive")
        for source in sources:
            if source.exists():
                source.rename(retained / source.name)
    finally:
        command(*compose, "start", "otel-collector")
    return str(retained)


def collect_capture(path, plan, state, row):
    ordinal = row["ordinal"]
    require(database_state() == EXPECTED_DB and not LOCK.exists(), "Unexpected fixture or measurement between captures")
    retained = isolate_spool(path, ordinal) if plan.get("profile") == FOLLOWUP else None
    previous = stack_snapshot()
    command("docker", "compose", "-f", "compose.microservices.yml", "restart", *sorted(SERVICES))
    ensure_ready()
    before = host_context()
    legacy.check_images(before["stack"], plan["frozen_model"]["images"])
    require(all(before["stack"][s]["started_at"] != previous[s]["started_at"] for s in SERVICES), "Applications did not restart freshly")
    atomic_json(path / f"context-before-{ordinal:03d}.json", before)
    verify_plan(path)
    runner = Runner(path / f"session-{ordinal:03d}.json")
    state["active_run_path"] = str(runner.run)
    save_state(path, state)
    print({"starting_session": ordinal, "total": 6, "case": row["case"]["id"], "condition": row["condition"],
        "archive_check_only": ordinal == 0}, flush=True)
    capture, quality = runner.run_session()
    doc, checked = read(capture / "manifest.json"), validate(capture)
    after = host_context()
    atomic_json(path / f"context-after-{ordinal:03d}.json", after)
    specific = legacy.audit_session(doc["config"], doc, read_jsonl(capture / "requests.jsonl"),
        read(capture / "labels/fault-receipt.json") if doc["config"]["fault"] else None)
    atomic_json(path / f"technical-quality-{ordinal:03d}.json", specific)
    after_db = database_state()
    passed = checked["status"] == "completed" and checked["quality_passed"] and specific["passed"] and before["stack"] == after["stack"] == doc["stack_before"]
    passed = passed and after_db == EXPECTED_DB and doc["source"]["fingerprint"] == plan["source"]["fingerprint"]
    item = {**row, "run_path": str(capture), "passed": bool(passed), "database_after": after_db,
        "manifest_sha256": file_hash(capture / "manifest.json"), "seal_sha256": file_hash(capture / "seal.json"),
        "measured_requests": quality["measured_requests"], "http_status_counts": quality["http_status_counts"], "generator_drops": quality["generator_drops"]}
    if retained:
        item["retained_archive"] = retained
    if ordinal == 0:
        state["archive_check"] = item
    else:
        state["sessions"].append(item)
    state.pop("active_run_path", None)
    save_state(path, state)
    print({"completed_session": ordinal, "passed": bool(passed), "quality_errors": checked.get("errors", []),
        "http_checks_passed": specific["passed"]}, flush=True)
    require(passed, "Technical checks failed; all attempts retained, no retry or continuation")


def run(path, max_sessions=None, max_minutes=75, check_only=False):
    path = pilot_path(path)
    plan = verify_plan(path, live_model=True)
    require(not LOCK.exists() and not BATCH_LOCK.exists(), "Environment is owned")
    require(max_sessions is None or type(max_sessions) is int and max_sessions > 0, "Invalid session limit")
    require(type(max_minutes) is int and 10 <= max_minutes <= 180, "Time budget must be 10..180 minutes")
    followup = plan.get("profile") == FOLLOWUP
    require(not check_only or followup and not (path / "collection.json").exists(), "Check-only needs a new follow-up plan")
    if (path / "collection.json").exists():
        verify_collection(path)
        state = read(path / "collection.json")
        require(state["status"] == "paused", "Only a clean paused pilot can resume; preserve failures")
    else:
        state = {"schema": "bank-matched-r2-collection/1.0", "status": "planned", "sessions": [],
            "plan_sha256": file_hash(path / "pilot.json"), "invocations": []}
    require(legacy.runtime() == plan["runtime"], "Python/package runtime changed")
    owner = {"kind": "matched-r2-pilot", "pid": os.getpid(), "study_path": str(path), "started_at_utc": utc()}
    BATCH_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with BATCH_LOCK.open("x", encoding="utf-8") as stream:
        import json
        json.dump(owner, stream)
        stream.flush()
        os.fsync(stream.fileno())
    timer, count = time.monotonic(), 0
    try:
        require(not LOCK.exists(), "A measurement acquired the environment concurrently")
        temporary = path / "current-source-check.zip"
        require(source_snapshot(temporary)["fingerprint"] == plan["source"]["fingerprint"], "Source changed since pilot planning")
        temporary.unlink()
        for p in CONTROL.glob("*-fault.json"):
            value = read(p)
            require(not value.get("fail") and value.get("delayMs", 0) == 0, "Fault control is enabled")
        if followup:
            ensure_ready()
        legacy.check_images(stack_snapshot(), plan["frozen_model"]["images"])
        require(database_state() == EXPECTED_DB, "Database is not at the clean baseline")
        state.setdefault("storage_baseline", legacy.storage_snapshot(path))
        state["status"] = "running"
        state["invocations"].append({"started_at_utc": utc(), "max_minutes": max_minutes, "max_sessions": max_sessions})
        (path / "stop-request.json").unlink(missing_ok=True)
        save_state(path, state)
        if followup and not state.get("archive_check"):
            disk = legacy.budget_reason(plan, state, legacy.storage_snapshot(path))
            require(not disk, f"Archive check storage guard: {disk}")
            row, _ = archive_check(read(path / "design-spec.json"), plan["seed"], path.name)
            collect_capture(path, plan, state, row)
        while len(state["sessions"]) < 6:
            row = plan["design"][len(state["sessions"])]
            boundary = len(state["sessions"]) % 2 == 0
            storage = legacy.storage_snapshot(path)
            why = "archive_check_complete" if check_only else None
            if boundary:
                if (path / "stop-request.json").exists():
                    why = "operator_stop"
                if max_sessions is not None and count >= max_sessions:
                    why = "session_limit"
                if time.monotonic() - timer + 660 > max_minutes * 60:
                    why = "time_budget_boundary"
            disk = legacy.budget_reason(plan, state, storage, 2 if boundary else 1)
            require(boundary or not disk, "Disk budget failed inside a matched pair; preserve partial data")
            why = disk or why
            if boundary and why:
                state.update(status="paused", pause_reason=why)
                break
            collect_capture(path, plan, state, row)
            count += 1
        else:
            state.update(status="completed", pause_reason=None)
        require(database_state() == EXPECTED_DB, "Final database differs")
    except BaseException as error:
        state.update(status="interrupted" if isinstance(error, KeyboardInterrupt) else "failed", error=str(error))
        raise
    finally:
        state["last_stopped_at_utc"] = utc()
        save_state(path, state)
        if not LOCK.exists():
            require(read(BATCH_LOCK) == owner, "Pilot lock ownership changed")
            BATCH_LOCK.unlink()
    return status(path)


def prepare(path, output=None):
    from experiments.campaign_processing import _process_admitted
    path = pilot_path(path)
    require(not LOCK.exists() and not BATCH_LOCK.exists(), "Environment is owned")
    checked = verify_collection(path)
    require(checked["ready_for_processing"], "Only a completed full pilot can be prepared")
    plan, state = read(path / "pilot.json"), read(path / "collection.json")
    rows = [{**r, "run_id": read(Path(r["run_path"]) / "manifest.json")["run_id"],
        "config": read(Path(r["run_path"]) / "manifest.json")["config"],
        "measurement_start_unix_ns": read(Path(r["run_path"]) / "manifest.json")["measurement_start_unix_ns"]} for r in state["sessions"]]
    entry = {"kind": "sealed-matched-r2-development-pilot", "path": str(path),
        "plan_sha256": file_hash(path / "pilot.json"), "state_sha256": file_hash(path / "collection.json"),
        "frozen_model": plan["frozen_model"], "model_fitted": False, "final_blind_test": False}
    duplicates = [{"sha256": plan["request_plan_sha256"][str(rows[n]["ordinal"])],
        "sessions": [rows[n]["run_id"], rows[n+1]["run_id"]], "intentional_matched_pair": True, "warning": None} for n in range(0, 6, 2)]
    output = OUTPUTS / path.name if output is None else output
    result = _process_admitted([entry], rows, duplicates, output)
    require(read(Path(output) / "processing.json")["source"]["fingerprint"] == plan["source"]["fingerprint"], "Pilot processing source differs")
    return result


def recover_pilot(path):
    path = pilot_path(path)
    plan = verify_plan(path)
    owner = read(BATCH_LOCK)
    require(owner.get("kind") == "matched-r2-pilot" and Path(owner["study_path"]).resolve() == path, "Lock belongs to another operation")
    require(type(owner["pid"]) is int and owner["pid"] > 0 and not models.process_alive(owner["pid"]), "Pilot owner is still alive or unknown")
    state = read(path / "collection.json")
    if plan.get("profile") == FOLLOWUP:
        command("docker", "compose", "-f", "compose.microservices.yml", "start", "otel-collector")
    if LOCK.exists():
        active = read(LOCK)
        require(active["pid"] == owner["pid"] and active["run_path"] == state["active_run_path"], "Active capture ownership differs")
        recover(active["run_path"])
        require(not LOCK.exists(), "Capture recovery incomplete")
    if state["status"] not in {"paused", "completed"}:
        state.update(status="interrupted", recovered_at_utc=utc(), error="Abrupt termination; preserve evidence and use a new reviewed plan")
        save_state(path, state)
    else:
        verify_collection(path)
    require(read(BATCH_LOCK) == owner, "Pilot owner changed during recovery")
    BATCH_LOCK.unlink()
    return status(path)
