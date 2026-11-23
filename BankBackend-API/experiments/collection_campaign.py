"""Bounded, resumable development-data campaigns; never fit or evaluate a model."""
import hashlib
import importlib.metadata
import json
import os
import platform
import random
import shutil
import sys
import time
import uuid
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from experiments.archive import read_jsonl
from experiments.engine import Runner, command, recover, source_snapshot, stack_snapshot, utc, validate
from experiments.fault_quality import audit_http
from experiments.fault_study import EXPECTED_DB, database_state
from experiments.healthy_repeats import ensure_ready, host_context
from experiments.protocol import (ARCHIVE, CONTROL, LOCK, REPO, RUNS, SERVICES,
    atomic_json, build_plan, digest, load_config)

STUDIES = REPO / "experiments/studies"
# Reuse the existing environment-wide batch lock so all old runners also refuse it.
BATCH_LOCK = CONTROL / "fault-study.lock"
PROFILES = ("pilot", "development", "healthy-train", "healthy-validation", "fault-development")
BALANCED_PROFILES = ("balanced-healthy", "balanced-pilot")
ALL_PROFILES = PROFILES + BALANCED_PROFILES
GIB = 1024**3


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def file_hash(path):
    checksum = hashlib.sha256()
    with Path(path).open("rb") as source:
        for block in iter(lambda: source.read(1024*1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def runtime():
    packages = {}
    for name in ("numpy", "pyarrow", "scikit-learn", "scipy", "joblib"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    return {"python": sys.version, "executable": sys.executable, "platform": platform.platform(),
        "packages": packages, "requirements_ml_sha256": file_hash(REPO / "requirements-ml.txt")}


def design(profile, repeats, seed, version=1, collection_day=1):
    if version == 3:
        from experiments.balanced_design import design as balanced
        return balanced(profile, repeats, seed, collection_day)
    if version == 2:
        from experiments.collection_design import design as design_v2
        return design_v2(profile, repeats, seed)
    require(profile in PROFILES, "Unknown collection profile")
    require(type(repeats) is int and 1 <= repeats <= 5, "Repeats must be 1..5")
    require(type(seed) is int and 0 <= seed <= 2**31-1, "Seed must be a non-negative 32-bit integer")
    require(profile != "pilot" or repeats == 1, "The pilot always has one three-session block")
    cases = [("healthy", "variable"), ("account-delay-250", "4"), ("transfer-error", "4")]
    if profile != "pilot":
        scenarios = ["healthy"] if profile.startswith("healthy-") else [
            "account-delay-250", "account-delay-700", "transfer-delay-700", "transfer-error"]
        cases = [(scenario, rate) for scenario in scenarios for rate in ("1", "4", "10", "variable")]
    rng, rows = random.Random(seed), []
    for repetition in range(1, repeats+1):
        block = list(cases)
        if profile != "pilot":
            rng.shuffle(block)
        for scenario, rate in block:
            rows.append({"ordinal": len(rows)+1, "repetition": repetition, "scenario": scenario,
                "traffic_pattern": rate, "seed": rng.randrange(2**31), "role":
                {"healthy-train": "train_candidate", "healthy-validation": "validation"}.get(profile, "development_only")})
    return rows


def config_for(row, campaign_name, profile):
    if row.get("recipe_version") == 3:
        from experiments.balanced_design import config_for as balanced
        return balanced(row, campaign_name, profile)
    if row.get("recipe_version") == 2:
        from experiments.collection_design import config_for as config_v2
        return config_v2(row, campaign_name, profile)
    duration = 120 if profile == "pilot" else 300 if row["scenario"] == "healthy" else 240
    if row["traffic_pattern"] == "variable":
        third = duration//3
        traffic = [{"start_seconds": i*third, "end_seconds": (i+1)*third, "rps": rate}
            for i, rate in enumerate((1, 10, 4))]
    else:
        traffic = [{"start_seconds": 0, "end_seconds": duration, "rps": int(row["traffic_pattern"])}]
    fault = None
    if row["scenario"] != "healthy":
        kind = "error" if row["scenario"] == "transfer-error" else "delay"
        fault = {"target": "bank-account" if row["scenario"].startswith("account") else "bank-transfer",
            "kind": kind, "start_seconds": 30 if profile == "pilot" else 60,
            "duration_seconds": 30 if profile == "pilot" else 60}
        if kind == "delay":
            fault["delay_ms"] = int(row["scenario"].split("-")[-1])
    return {"schema": "bank-experiment/1.0", "name": f"collect-{row['ordinal']:03d}-{row['scenario']}",
        "seed": row["seed"], "warmup_seconds": 90, "duration_seconds": duration,
        "max_in_flight": 32, "max_dispatch_lag_ms": 250,
        "mix": {"transfer": .6, "balance": .25, "history": .15}, "traffic": traffic, "fault": fault,
        "partition": row["role"], "purpose": "collection_campaign_v1_"+profile,
        "lifecycle_group": campaign_name+f":session-{row['ordinal']:03d}", "lifecycle_condition": "fresh"}


def campaign_path(path):
    path = Path(path).resolve()
    require(path.is_relative_to(STUDIES.resolve()) and path != STUDIES.resolve(), "Campaign must stay in experiments/studies")
    return path


def verify_plan(path):
    path = campaign_path(path)
    plan, seal = read(path / "campaign.json"), read(path / "plan-seal.json")
    require(plan["schema"] in {"bank-collection-campaign/1.0", "bank-collection-campaign/2.0", "bank-collection-campaign/3.0"}, "Unsupported campaign schema")
    if "completion_of" in plan:
        from experiments.balanced_completion import verify_definition
        expected_rows = verify_definition(plan)
    else:
        expected_rows = design(plan["profile"], plan["repeats"], plan["seed"], plan.get("recipe_version", 1), plan.get("collection_day", 1))
    require(plan["schema"] == f"bank-collection-campaign/{plan.get('recipe_version', 1)}.0", "Recipe/schema versions differ")
    require(plan["design"] == expected_rows, "Design differs from the registered recipe")
    names = {"campaign.json", "campaign-sources.zip", *[f"session-{r['ordinal']:03d}.json" for r in expected_rows]}
    require(set(seal["files_sha256"]) == names, "Plan seal inventory differs")
    for name, checksum in seal["files_sha256"].items():
        require((path / name).resolve().is_relative_to(path) and file_hash(path / name) == checksum, "Plan checksum mismatch: "+name)
    with zipfile.ZipFile(path / "campaign-sources.zip") as archive:
        hashes = plan["source"]["files_sha256"]
        require(archive.testzip() is None and set(archive.namelist()) == set(hashes), "Source ZIP inventory differs")
        require(all(hashlib.sha256(archive.read(name)).hexdigest() == value for name, value in hashes.items()), "Archived source differs")
    for row in expected_rows:
        config = load_config(path / f"session-{row['ordinal']:03d}.json")
        require(config == config_for(row, path.name, plan["profile"]), "Session config differs from recipe")
        require(digest(build_plan(config)) == plan["request_plan_sha256"][str(row["ordinal"])], "Workload plan differs")
    if plan.get("recipe_version") == 2:
        from experiments.collection_design import diversity_report
        configs = [load_config(path / f"session-{r['ordinal']:03d}.json") for r in expected_rows]
        require(plan["diversity"] == diversity_report(expected_rows, configs, [build_plan(c) for c in configs]), "Diversity evidence differs")
    if plan.get("recipe_version") == 3:
        from experiments.balanced_design import diversity_report
        configs = [load_config(path / f"session-{r['ordinal']:03d}.json") for r in expected_rows]
        require(plan["diversity"] == diversity_report(expected_rows, configs, [build_plan(c) for c in configs]), "Balanced coverage evidence differs")
    return plan


def create_campaign(profile, repeats=2, seed=None, min_free_gib=10, max_growth_gib=8, recipe_version=1, collection_day=1, completion_parent=None):
    require(not LOCK.exists() and not BATCH_LOCK.exists(), "Environment is owned by an active/interrupted experiment")
    seed = seed if seed is not None else int.from_bytes(os.urandom(4), "big") % 2**31
    require(recipe_version in {1, 2, 3} and not (recipe_version == 1 and profile == "development"), "Unsupported recipe/profile")
    require(recipe_version == 3 or collection_day == 1, "Collection-day counterbalancing requires recipe 3")
    completion_link, original = None,None
    if completion_parent is not None:
        from experiments.balanced_completion import definition
        original,rows,completion_link = definition(completion_parent)
        require(recipe_version == 3 and profile == original["profile"] and repeats == original["repeats"] and
            seed == original["seed"] and collection_day == original["collection_day"], "Completion parameters differ from parent")
    else:
        rows = design(profile, repeats, seed, recipe_version, collection_day)
    require(type(min_free_gib) is int and 5 <= min_free_gib <= 100, "Minimum free GiB must be 5..100")
    require(type(max_growth_gib) is int and 1 <= max_growth_gib <= 100, "Growth budget GiB must be 1..100")
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"-collection-"+profile+("-completion" if completion_link else "")+"-"+uuid.uuid4().hex[:8]
    path = STUDIES / name
    path.mkdir(parents=True, exist_ok=False)
    hashes, traffic_seconds, measured, all_requests = {}, 0, 0, 0
    for row in rows:
        file = path / f"session-{row['ordinal']:03d}.json"
        atomic_json(file, config_for(row, name, profile))
        config = load_config(file)
        requests = build_plan(config)
        hashes[str(row["ordinal"])] = digest(requests)
        traffic_seconds += config["warmup_seconds"]+config["duration_seconds"]
        measured += sum(item["offset_ns"] >= 0 for item in requests)
        all_requests += len(requests)
    plan = {"schema": f"bank-collection-campaign/{recipe_version}.0", "recipe_version": recipe_version, "created_at_utc": utc(), "profile": profile,
        "repeats": repeats, "seed": seed, "design": rows, "request_plan_sha256": hashes,
        "source": source_snapshot(path / "campaign-sources.zip"), "runtime": runtime(),
        "limits": {"min_free_bytes": min_free_gib*GIB, "max_growth_bytes": max_growth_gib*GIB,
            "enforcement": "between sessions; leave at least 512 MiB budget headroom before the next bounded session"},
        "expected": {"sessions": len(rows), "traffic_seconds": traffic_seconds,
            "measured_requests": measured, "all_requests_with_warmup": all_requests,
            "estimated_minutes_including_overhead": [round(traffic_seconds/60+len(rows)*.75), round(traffic_seconds/60+len(rows)*2)]},
        "policy": {"development_data_only": True, "final_blind_test": False, "model_fitted": False,
            "model_performance_gate": False, "restart": "all five applications before every session; retain databases",
            "pause": "finish and verify current session; resume only a clean paused prefix",
            "failure": "stop on first technical failure; preserve all attempts, no automatic retry or resume",
            "missing_observations": "retain missingness; no imputation or model-coverage rejection",
            "research_sufficiency_claimed": False}}
    if recipe_version == 2:
        from experiments.collection_design import diversity_report
        configs = [load_config(path / f"session-{r['ordinal']:03d}.json") for r in rows]
        plan["diversity"] = diversity_report(rows, configs, [build_plan(c) for c in configs])
        plan["policy"]["paired_controls"] = "development only; identical request plans, independent process lifecycles; random pair order"
    if recipe_version == 3:
        from experiments.balanced_design import diversity_report
        configs = [load_config(path / f"session-{r['ordinal']:03d}.json") for r in rows]
        plan["collection_day"] = collection_day
        plan["diversity"] = diversity_report(rows, configs, [build_plan(c) for c in configs])
        plan["policy"].update(restart="all five applications before each two-capture role-isolated block; continue unchanged for its second capture",
            pause="finish and verify both captures in the current process block; then pause",
            day_index="planned replication index, not proof of collection on different calendar dates")
    if completion_link:
        from experiments.balanced_completion import source_compatibility
        plan["completion_of"] = completion_link
        plan["source_compatibility"] = source_compatibility(original["source"],plan["source"])
        plan["policy"].update(partial_daily_design=True, original_workloads_preserved=True,
            completion="Only missing complete blocks in a new campaign; never resume or rewrite the failed parent")
    atomic_json(path / "campaign.json", plan)
    files = ["campaign.json", "campaign-sources.zip", *[f"session-{r['ordinal']:03d}.json" for r in rows]]
    atomic_json(path / "plan-seal.json", {"files_sha256": {name: file_hash(path / name) for name in files}})
    verify_plan(path)
    return path


def directory_bytes(path):
    total = 0
    for file in Path(path).rglob("*"):
        try:
            if file.is_file():
                total += file.stat().st_size
        except FileNotFoundError:  # Collector may rotate a file between enumeration and stat.
            pass
    return total


def storage_snapshot(path):
    return {"free_bytes": shutil.disk_usage(path).free,
        "tracked_bytes": directory_bytes(RUNS)+directory_bytes(ARCHIVE)+directory_bytes(path),
        "scope": "run archives + Collector spool + this campaign; Docker volume growth is additionally reflected in free disk"}


def budget_reason(plan, state, storage, reserve_sessions=1):
    headroom = reserve_sessions*512*1024**2
    if storage["free_bytes"] < plan["limits"]["min_free_bytes"]+headroom:
        return "minimum_free_disk_headroom"
    if storage["tracked_bytes"]-state["storage_baseline"]["tracked_bytes"]+headroom > plan["limits"]["max_growth_bytes"]:
        return "growth_budget_headroom"
    return None


def audit_session(config, manifest, rows, receipt=None):
    if config["fault"]:
        return audit_http(config, manifest, rows, receipt or {})
    expected, seen, invalid = {r["seq"]: r for r in build_plan(config)}, set(), []
    measurement = manifest.get("measurement_start_unix_ns", 0)
    for row in rows:
        seq = row.get("seq")
        item = expected.get(seq)
        start, end = row.get("started_unix_ns"), row.get("finished_unix_ns")
        valid = item is not None and seq not in seen and all(row.get(k) == v for k, v in item.items())
        valid = valid and row.get("outcome") == "http" and row.get("http_status") == 200
        valid = valid and type(start) is int and type(end) is int and end >= start
        valid = valid and row.get("scheduled_unix_ns") == measurement+row.get("offset_ns", 0)
        if not valid:
            invalid.append(seq)
        seen.add(seq)
    return {"passed": not invalid and len(rows) == len(expected) and seen == set(expected),
        "invalid_request_sequences": invalid, "planned_requests": len(expected),
        "observed_requests": len(rows), "all_http_status_counts": dict(Counter(str(r.get("http_status")) for r in rows))}


def metadata_files(state):
    names = {"campaign.json", "plan-seal.json", "campaign-sources.zip", "state.json", "summary.md"}
    for row in state["sessions"]:
        names.update(f"{kind}-{row['ordinal']:03d}.json" for kind in ("context-before", "context-after", "technical-quality"))
    return names


def save_state(path, state):
    state["updated_at_utc"] = utc()
    atomic_json(path / "state.json", state)
    lines = ["# Veri toplama paketi", "", f"Durum: **{state['status']}**; tamamlanan: **{len(state['sessions'])}**.",
        "", "Bu paket gelistirme verisidir; nihai kor test veya model basarisi degildir.",
        "", "| Oturum | Senaryo | Trafik | Teknik kabul |", "|---|---|---|---|"]
    lines += [f"| {r['ordinal']} | {r['scenario']} | {r['traffic_pattern']} | {r['passed']} |" for r in state["sessions"]]
    lines += ["", "Durma nedeni: "+str(state.get("pause_reason") or state.get("error") or "yok"),
        "", "Ayrintilar state.json ve her oturumun ham arsivindedir. Eksik gozlem otomatik doldurulmaz."]
    (path / "summary.md").write_text("\n".join(lines)+"\n", encoding="utf-8")


def seal_state(path, state):
    atomic_json(path / "state-seal.json", {"files_sha256": {name: file_hash(path / name) for name in sorted(metadata_files(state))}})


def check_images(stack, images):
    require({name: item["image_id"] for name, item in stack.items()} == images, "Stack images changed")
    require(all(stack[name]["status"] == "running" for name in SERVICES), "Application is not running")


def continuing(row):
    return row.get("recipe_version") == 3 and row["condition"] == "continuing"


def check_continuity(path, row, previous, stack):
    require(previous and previous["passed"] and previous.get("lifecycle_block") == row["lifecycle_block"] and
        previous["role"] == row["role"] and previous["ordinal"] == row["ordinal"]-1 and previous["condition"] == "fresh",
        "Continuing capture lacks an accepted preceding capture in the same role/block")
    after = read(path / f"context-after-{previous['ordinal']:03d}.json")["stack"]
    require(stack == after, "Process or infrastructure changed before the continuing capture")


def verify_campaign(path):
    path = campaign_path(path)
    plan, state = verify_plan(path), read(path / "state.json")
    require(state["plan_sha256"] == file_hash(path / "campaign.json"), "State refers to another plan")
    require(state["status"] in {"paused", "completed", "failed", "interrupted"}, "Campaign is still running; use status")
    hashes = read(path / "state-seal.json")["files_sha256"]
    require(set(hashes) == metadata_files(state), "State seal inventory differs")
    require(all((path / name).resolve().is_relative_to(path) and file_hash(path / name) == value for name, value in hashes.items()), "State metadata checksum mismatch")
    require(len(state["sessions"]) <= len(plan["design"]), "Too many attempted sessions")
    seen, last_end = set(), 0
    for index, item in enumerate(state["sessions"]):
        row = plan["design"][index]
        require(all(item[k] == v for k, v in row.items()), "Session order or role changed")
        run = Path(item["run_path"]).resolve()
        require(run.is_relative_to(RUNS.resolve()), "Run path escapes experiments/runs")
        require(file_hash(run / "manifest.json") == item["manifest_sha256"] and file_hash(run / "seal.json") == item["seal_sha256"], "Run binding changed")
        checked = validate(run)
        doc = read(run / "manifest.json")
        require(doc["config"] == config_for(row, path.name, plan["profile"]), "Measured config differs from recipe")
        before, after = (read(path / f"context-{when}-{row['ordinal']:03d}.json") for when in ("before", "after"))
        specific = audit_session(doc["config"], doc, read_jsonl(run / "requests.jsonl"),
            read(run / "labels/fault-receipt.json") if (run / "labels/fault-receipt.json").exists() else {})
        if item["passed"]:
            require(checked["status"] == "completed" and checked["integrity_passed"] and checked["quality_passed"] and specific["passed"], "Accepted session fails technical checks")
            check_images(before["stack"], state["stack_images"])
            check_images(after["stack"], state["stack_images"])
            require(doc["source"]["fingerprint"] == plan["source"]["fingerprint"], "Measured source changed")
            require(all(before["stack"][s] == after["stack"][s] == doc["stack_before"][s] for s in SERVICES), "Lifecycle changed during session")
            if plan.get("recipe_version") == 3:
                require(before["stack"] == after["stack"] == doc["stack_before"], "Balanced infrastructure changed during capture")
            if continuing(row):
                check_continuity(path, row, state["sessions"][index-1] if index else None, before["stack"])
            else:
                require(all((s, before["stack"][s]["started_at"]) not in seen for s in SERVICES), "Lifecycle reused across sessions")
            require(doc["capture_start_unix_ns"] >= last_end, "Session capture overlap")
            last_end = doc["capture_end_unix_ns"]
            seen.update((s, before["stack"][s]["started_at"]) for s in SERVICES)
            require(item["database_after"] == state["database_before"] == EXPECTED_DB, "Database cleanup evidence differs")
        require(read(path / f"technical-quality-{row['ordinal']:03d}.json") == specific, "Saved HTTP audit differs")
    if state["status"] in {"paused", "completed"}:
        require(all(item["passed"] for item in state["sessions"]) and not state.get("active_run_path"), "Only a clean prefix can be paused/completed")
        require(plan.get("recipe_version") != 3 or not state["sessions"] or continuing(state["sessions"][-1]), "A balanced campaign can pause only after a complete process block")
    if state["status"] == "completed":
        require(len(state["sessions"]) == len(plan["design"]), "Completed campaign lacks sessions")
    return {"integrity_passed": True, "status": state["status"], "completed_sessions": sum(r["passed"] for r in state["sessions"]),
        "planned_sessions": len(plan["design"]), "ready_for_review": state["status"] == "completed", "final_blind_test": False}


def status(path):
    path = campaign_path(path)
    plan = read(path / "campaign.json")
    state = read(path / "state.json") if (path / "state.json").exists() else {"status": "planned", "sessions": []}
    result = {"campaign_path": str(path), "profile": plan["profile"], "status": state["status"],
        "completed_sessions": sum(r["passed"] for r in state["sessions"]), "planned_sessions": len(plan["design"]),
        "expected": plan["expected"], "pause_reason": state.get("pause_reason"), "error": state.get("error"),
        "stop_requested": (path / "stop-request.json").exists(), "free_disk_gib": round(shutil.disk_usage(path).free/GIB, 2)}
    if plan.get("recipe_version") == 3:
        result.update(collection_day=plan["collection_day"], pause_boundary="two-capture process block")
    if state.get("active_run_path"):
        file = Path(state["active_run_path"]) / "manifest.json"
        if file.exists():
            active = read(file)
            result["active"] = {k: active.get(k) for k in ("run_id", "phase", "dispatched_so_far", "planned_request_count")}
    return result


def request_stop(path):
    path = campaign_path(path)
    require((path / "state.json").exists() and read(path / "state.json")["status"] == "running", "No running campaign to pause")
    atomic_json(path / "stop-request.json", {"requested_at_utc": utc(), "policy": "finish current session; do not abort or retry it"})
    return {"stop_requested": True, "takes_effect": "at the next session boundary"}


def release_owner(path):
    if BATCH_LOCK.exists():
        owner = read(BATCH_LOCK)
        require(owner["kind"] == "collection-campaign" and owner["pid"] == os.getpid() and Path(owner["study_path"]).resolve() == path, "Batch owner changed")
        BATCH_LOCK.unlink()


def run_campaign(path, max_sessions=None, max_minutes=240, power_protection=None):
    path = campaign_path(path)
    plan = verify_plan(path)
    require(max_sessions is None or type(max_sessions) is int and max_sessions >= 1, "Max sessions must be positive")
    require(type(max_minutes) is int and 5 <= max_minutes <= 1440, "Max minutes must be 5..1440")
    require(not LOCK.exists() and not BATCH_LOCK.exists(), "Environment is owned; use status/recover, never delete locks")
    if (path / "state.json").exists():
        verify_campaign(path)
        state = read(path / "state.json")
        require(state["status"] == "paused", "Only a clean paused campaign can resume; failures require inspection and a new plan")
    else:
        state = {"schema": "bank-collection-state/1.0", "status": "planned", "sessions": [],
            "plan_sha256": file_hash(path / "campaign.json"), "invocations": [], "started_at_utc": utc()}
    require(runtime() == plan["runtime"], "Python/package runtime changed since planning")
    CONTROL.mkdir(parents=True, exist_ok=True)
    with BATCH_LOCK.open("x", encoding="utf-8") as file:
        json.dump({"kind": "collection-campaign", "pid": os.getpid(), "study_path": str(path), "started_at_utc": utc()}, file)
        file.flush()
        os.fsync(file.fileno())
    timer, count = time.monotonic(), 0
    try:
        require(not LOCK.exists(), "An experiment acquired the environment concurrently")
        temporary = path / "current-source-check.zip"
        try:
            require(source_snapshot(temporary)["fingerprint"] == plan["source"]["fingerprint"], "Source changed since planning; create a new campaign")
        finally:
            temporary.unlink(missing_ok=True)
        for file in CONTROL.glob("*-fault.json"):
            control = read(file)
            require(not control.get("fail") and control.get("delayMs", 0) == 0, "A fault control is still enabled")
        stack, database = stack_snapshot(), database_state()
        require(database == EXPECTED_DB, "Database is not at the verified clean baseline")
        images = {name: row["image_id"] for name, row in stack.items()}
        if "completion_of" in plan:
            parent_images = read(Path(plan["completion_of"]["campaign_path"]) / "state.json")["stack_images"]
            require(images == parent_images, "Completion runtime images differ from parent")
        if "stack_images" in state:
            require(state["stack_images"] == images, "Images changed while paused")
        state.setdefault("stack_images", images)
        state.setdefault("database_before", database)
        state.setdefault("storage_baseline", storage_snapshot(path))
        state.update(status="running", owner_pid=os.getpid())
        state.pop("pause_reason", None)
        state["invocations"].append({"started_at_utc": utc(), "max_sessions": max_sessions, "max_minutes": max_minutes,
            "power_protection": power_protection})
        # A stale stop request from the previous clean pause is consumed here.
        (path / "stop-request.json").unlink(missing_ok=True)
        save_state(path, state)
        while len(state["sessions"]) < len(plan["design"]):
            row = plan["design"][len(state["sessions"])]
            config = config_for(row, path.name, plan["profile"])
            reason = "operator_stop" if (path / "stop-request.json").exists() else None
            if max_sessions is not None and count >= max_sessions:
                reason = "session_limit"
            reserve = config["warmup_seconds"]+config["duration_seconds"]+120
            if plan.get("recipe_version") == 3 and not continuing(row):
                following = config_for(plan["design"][len(state["sessions"])+1], path.name, plan["profile"])
                reserve += following["warmup_seconds"]+following["duration_seconds"]+120
            if time.monotonic()-timer+reserve > max_minutes*60:
                reason = "time_budget_boundary"
            state["storage_latest"] = storage_snapshot(path)
            storage_reason = budget_reason(plan, state, state["storage_latest"],
                2 if plan.get("recipe_version") == 3 and not continuing(row) else 1)
            if continuing(row):
                require(not storage_reason, "Disk budget failed within a process block; preserve partial campaign for inspection")
                reason = None  # Finish the role-isolated block before honoring operator/session/time pauses.
            else:
                reason = storage_reason or reason
            if reason:
                state.update(status="paused", pause_reason=reason)
                break
            require(not LOCK.exists(), "Unexpected active session between campaign sessions")
            require(database_state() == database, "Database changed between sessions")
            old_stack = stack_snapshot()
            if continuing(row):
                check_continuity(path, row, state["sessions"][-1] if state["sessions"] else None, old_stack)
            else:
                command("docker", "compose", "-f", "compose.microservices.yml", "restart", *sorted(SERVICES))
            ensure_ready()
            before = host_context()
            check_images(before["stack"], images)
            if continuing(row):
                require(before["stack"] == old_stack, "Continuing lifecycle changed during readiness")
            else:
                require(all(before["stack"][s]["started_at"] != old_stack[s]["started_at"] for s in SERVICES), "Restart did not create fresh application lifecycles")
            atomic_json(path / f"context-before-{row['ordinal']:03d}.json", before)
            verify_plan(path)
            runner = Runner(path / f"session-{row['ordinal']:03d}.json")
            state["active_run_path"] = str(runner.run)
            save_state(path, state)
            print(json.dumps({"starting_session": row["ordinal"], "total": len(plan["design"]), **row}), flush=True)
            run, quality = runner.run_session()
            doc = read(run / "manifest.json")
            after = host_context()
            atomic_json(path / f"context-after-{row['ordinal']:03d}.json", after)
            base = validate(run)
            try:
                specific = audit_session(config, doc, read_jsonl(run / "requests.jsonl"),
                    read(run / "labels/fault-receipt.json") if (run / "labels/fault-receipt.json").exists() else {})
            except (KeyError, ValueError, TypeError) as error:
                specific = {"passed": False, "error": str(error)}
            atomic_json(path / f"technical-quality-{row['ordinal']:03d}.json", specific)
            after_db = database_state()
            unchanged = all(before["stack"][s] == after["stack"][s] == doc["stack_before"][s] for s in SERVICES)
            if plan.get("recipe_version") == 3:
                unchanged = unchanged and before["stack"] == after["stack"] == doc["stack_before"]
            passed = base["status"] == "completed" and base["quality_passed"] and specific["passed"] and unchanged
            passed = passed and after_db == database and doc["source"]["fingerprint"] == plan["source"]["fingerprint"]
            passed = passed and {s: item["image_id"] for s, item in after["stack"].items()} == images
            item = {**row, "run_path": str(run), "passed": passed, "base_quality": base,
                "specific_quality_passed": specific["passed"], "database_after": after_db,
                "manifest_sha256": file_hash(run / "manifest.json"), "seal_sha256": file_hash(run / "seal.json"),
                "measured_requests": quality["measured_requests"], "http_status_counts": quality["http_status_counts"],
                "generator_drops": quality["generator_drops"]}
            state["sessions"].append(item)
            state.pop("active_run_path", None)
            save_state(path, state)
            seal_state(path, state)
            print(json.dumps({"completed_session": row["ordinal"], "passed": passed, "remaining": len(plan["design"])-len(state["sessions"])}), flush=True)
            require(passed, "Technical checks failed; all records retained, no retry or continuation")
            count += 1
        else:
            state["status"] = "completed"
        require(database_state() == database, "Final database differs from baseline")
        state["storage_latest"] = storage_snapshot(path)
    except BaseException as error:
        state.update(status="interrupted" if isinstance(error, KeyboardInterrupt) else "failed", error=str(error) or type(error).__name__)
        raise
    finally:
        state["last_stopped_at_utc"] = utc()
        if state["invocations"]:
            state["invocations"][-1]["wall_seconds"] = round(time.monotonic()-timer, 3)
        save_state(path, state)
        seal_state(path, state)
        if not LOCK.exists():
            release_owner(path)
        print(json.dumps({"campaign_path": str(path), "status": state["status"], "sessions": len(state["sessions"]), "pause_reason": state.get("pause_reason")}), flush=True)
    return status(path)


def recover_campaign(path):
    path = campaign_path(path)
    verify_plan(path)
    owner = read(BATCH_LOCK)
    require(owner.get("kind") == "collection-campaign" and Path(owner["study_path"]).resolve() == path, "Batch belongs to another collector")
    pid = int(owner["pid"])
    if os.name == "nt":
        alive = command("powershell", "-NoProfile", "-Command", f"if (Get-Process -Id {pid} -ErrorAction SilentlyContinue) {{ Write-Output 'alive' }}") == "alive"
    else:
        try:
            os.kill(pid, 0)
            alive = True
        except ProcessLookupError:
            alive = False
    require(not alive, "Collector owner is still alive; recovery refused")
    state = read(path / "state.json") if (path / "state.json").exists() else {
        "schema": "bank-collection-state/1.0", "sessions": [], "invocations": [], "plan_sha256": file_hash(path / "campaign.json")}
    if LOCK.exists():
        active = read(LOCK)
        require(active["pid"] == pid and Path(active["run_path"]).resolve() == Path(state["active_run_path"]).resolve(), "Active session ownership differs")
        recover(active["run_path"])
        require(not LOCK.exists(), "Session cleanup failed; lock retained")
    if state.get("status") in {"completed", "paused"}:
        verify_campaign(path)  # Crash after sealing, before releasing the final lock.
    else:
        state.update(status="interrupted", recovered_at_utc=utc(), error="Abrupt termination; preserve partial data and create a new campaign after inspection")
        save_state(path, state)
        seal_state(path, state)
    require(read(BATCH_LOCK) == owner, "Batch owner changed during recovery")
    BATCH_LOCK.unlink()
    return {"status": state["status"], "sessions": len(state["sessions"]), "partial_data_is_complete": False}
