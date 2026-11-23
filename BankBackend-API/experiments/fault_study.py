"""Collect a sealed fault plan; keep its original study.json byte-for-byte intact."""
import json
import hashlib
import os
import zipfile
from pathlib import Path

from experiments.archive import read_jsonl
from experiments.engine import Runner, command, recover, source_snapshot, sql, stack_snapshot, utc, validate
from experiments.fault_plan import config_for, file_hash, frozen_context, read, require, verify_plan
from experiments.fault_quality import audit_http, iso_ns
from experiments.healthy_repeats import ensure_ready, host_context
from experiments.protocol import CONTROL, LOCK, REPO, RUNS, SERVICES, atomic_json, digest
from ml_data.repeat_context import audit_contexts

BATCH_LOCK = CONTROL / "fault-study.lock"
EXPECTED_DB = {"account": {"accounts": 3, "movements": 1, "receipts": 0, "outbox": 0},
    "customer": {"customers": 3, "active_customers": 3}, "risk": {"alerts": 0, "processed_events": 0}}


def database_state():
    return {"account": json.loads(sql("SELECT json_build_object('accounts',(SELECT COUNT(*) FROM hesaplar),'movements',(SELECT COUNT(*) FROM islem_hareketleri),'receipts',(SELECT COUNT(*) FROM transfer_requests),'outbox',(SELECT COUNT(*) FROM risk_outbox))")),
        "customer": json.loads(sql("SELECT json_build_object('customers',COUNT(*),'active_customers',COUNT(*) FILTER(WHERE aktif_mi)) FROM musteriler", "customer-db", "bank_customers")),
        "risk": json.loads(sql("SELECT json_build_object('alerts',(SELECT COUNT(*) FROM risk_masasi),'processed_events',(SELECT COUNT(*) FROM processed_events))", "risk-db", "bank_risk"))}


def historical_context(bundle, previous_features):
    from ml_models.heldout import prepared_record
    model = read(Path(bundle) / "manifest.json")
    paths = [Path(model["feature_path"]), *map(Path, previous_features)]
    processes, groups, inputs, intervals = set(), set(), [], []
    for index, path in enumerate(paths):
        metadata, starts, _ = prepared_record(path, read(path / "manifest.json"))
        require(index == 0 or all(row["source"] == "bank" and row["role"] == "test" for row in metadata["sessions"]), "Previous test inputs must contain Bank test sessions only")
        processes |= starts
        groups.update(row["split_group"] for row in metadata["sessions"])
        inputs.append({"path": str(path.resolve()), "sha256": file_hash(path / "manifest.json")})
        for row in metadata["sessions"]:
            run = read(Path(row["source_path"]) / "manifest.json")
            intervals.append({"session_id": row["session_id"], "start_unix_ns": run["capture_start_unix_ns"], "end_unix_ns": run["capture_end_unix_ns"]})
    return {"processes": [list(item) for item in sorted(processes)], "groups": sorted(groups), "feature_manifests": inputs,
        "capture_intervals": sorted(intervals, key=lambda row: row["start_unix_ns"])}


def disjoint_capture(document, history):
    start, end = document["capture_start_unix_ns"], document["capture_end_unix_ns"]
    return end > start and all(end <= row["start_unix_ns"] or start >= row["end_unix_ns"] for row in history.get("capture_intervals", []))


def load_plan(study, proof):
    study = Path(study).resolve()
    accepted = read(proof)
    require(accepted["passed"] and Path(accepted["study_path"]).resolve() == study and
            accepted["study_sha256"] == file_hash(study / "study.json"), "Plan differs from preregistration proof")
    verify_plan(study)
    return read(study / "study.json"), read(study / "design-spec.json")


def check_stack(stack, images, seen):
    for name in SERVICES:
        item = stack[name]
        require(item["status"] == "running" and item["image_id"] == images[name], "Application image/status differs from training")
        require((name, item["started_at"]) not in seen, "Application process lifecycle was reused")


def preflight(study, proof, previous_features, live=False):
    require(bool(previous_features), "Previous healthy test inputs cannot be omitted")
    require(not BATCH_LOCK.exists(), "An active/interrupted fault study owns the environment")
    plan, _ = load_plan(study, proof)
    require(not (Path(study) / "collection.json").exists(), "Collection already attempted; no automatic retry")
    history = historical_context(plan["frozen_model"]["binding"]["bundle_path"], previous_features)
    for file in CONTROL.glob("*-fault.json"):
        control = read(file)
        require(not control.get("fail") and control.get("delayMs", 0) == 0, "Fault control must be disabled before collection")
    result = {"passed": True, "live_environment_checked": live, "history": history,
        "study_sha256": file_hash(Path(study) / "study.json"), "collector_implemented": True, "traffic_started": False}
    if live:
        stack = stack_snapshot()
        # A restart is performed by run(); current processes need not be fresh.
        check_stack(stack, plan["frozen_model"]["application_images"], set())
        state = database_state()
        require(state == EXPECTED_DB, "Database is not at the verified clean fixture baseline")
        result.update(stack=stack, database=state)
    return result


def collection_files(record):
    names = ["study.json", "design-spec.json", "planning-sources.zip", "collection.json", "collection-sources.zip", "historical-context.json"]
    names += [f"session-{row['ordinal']:02d}.json" for row in record["design"]]
    for row in record["sessions"]:
        names += [f"context-{row['ordinal']:02d}-before.json", f"context-{row['ordinal']:02d}-after.json", f"fault-quality-{row['ordinal']:02d}.json"]
    return names


def save_collection(study, record, seal=False):
    atomic_json(study / "collection.json", record)
    if seal:
        names = collection_files(record)
        atomic_json(study / "collection-seal.json", {"files_sha256": {name: file_hash(study / name) for name in names}})


def release_batch(study):
    if BATCH_LOCK.exists():
        owner = read(BATCH_LOCK)
        require(Path(owner["study_path"]).resolve() == study and owner["pid"] == os.getpid(), "Fault study lock ownership changed")
        BATCH_LOCK.unlink()


def run_study(study, proof, previous_features):
    study = Path(study).resolve()
    checked = preflight(study, proof, previous_features, live=True)
    plan, spec = load_plan(study, proof)
    history = checked["history"]
    seen = {tuple(item) for item in history["processes"]}
    record = {"schema": "bank-fault-collection/1.0", "status": "running", "started_at_utc": utc(),
        "owner_pid": os.getpid(), "plan_sha256": checked["study_sha256"], "design": plan["design"],
        "sessions": [], "preregistration_proof": {"path": str(Path(proof).resolve()), "sha256": file_hash(proof)},
        "previous_test_features": [str(Path(path).resolve()) for path in previous_features],
        "database_before": checked["database"], "stack_images": {name: row["image_id"] for name, row in checked["stack"].items()}}
    CONTROL.mkdir(parents=True, exist_ok=True)
    with BATCH_LOCK.open("x", encoding="utf-8") as file:
        json.dump({"pid": os.getpid(), "study_path": str(study), "started_at_utc": record["started_at_utc"]}, file)
    try:
        atomic_json(study / "historical-context.json", history)
        record["source"] = source_snapshot(study / "collection-sources.zip")
        save_collection(study, record)
        for row in plan["design"]:
            require(not LOCK.exists(), "Unexpected experiment lock between sessions")
            command("docker", "compose", "-f", "compose.microservices.yml", "restart", *sorted(SERVICES))
            ensure_ready()
            before = host_context()
            check_stack(before["stack"], plan["frozen_model"]["application_images"], seen)
            require({name: item["image_id"] for name, item in before["stack"].items()} == record["stack_images"], "Infrastructure images changed")
            require(config_for(spec, row, study.name) == read(row["config_path"]), "Session configuration changed")
            atomic_json(study / f"context-{row['ordinal']:02d}-before.json", before)
            runner = Runner(row["config_path"])
            require(runner.config == config_for(spec, row, study.name) and digest(runner.plan) == row["plan_sha256"], "Runner input changed before dispatch")
            record["active_run_path"] = str(runner.run)
            save_collection(study, record)
            print(json.dumps({"starting_session": row["ordinal"], "scenario": row["scenario"], "rps": row["rps"]}), flush=True)
            run, _ = runner.run_session()
            document = read(run / "manifest.json")
            after = host_context()
            atomic_json(study / f"context-{row['ordinal']:02d}-after.json", after)
            base = validate(run)
            specific = audit_http(document["config"], document, read_jsonl(run / "requests.jsonl"), read(run / "labels/fault-receipt.json") if (run / "labels/fault-receipt.json").exists() else {})
            atomic_json(study / f"fault-quality-{row['ordinal']:02d}.json", specific)
            unchanged = all(before["stack"][name] == after["stack"][name] == document["stack_before"][name] for name in SERVICES)
            item = {**row, "run_path": str(run), "base_quality": base, "fault_quality_passed": specific["passed"],
                "source_unchanged": document["source"]["fingerprint"] == record["source"]["fingerprint"], "lifecycle_unchanged": unchanged,
                "capture_disjoint_from_history": disjoint_capture(document, history),
                "manifest_sha256": file_hash(run / "manifest.json"), "seal_sha256": file_hash(run / "seal.json")}
            record["sessions"].append(item)
            record.pop("active_run_path", None)
            save_collection(study, record)
            print(json.dumps({"completed_session": row["ordinal"], "quality_passed": base["quality_passed"] and specific["passed"]}), flush=True)
            require(base["status"] == "completed" and base["integrity_passed"] and base["quality_passed"] and
                    specific["passed"] and unchanged and item["source_unchanged"] and item["capture_disjoint_from_history"], "Session technical checks failed; no retry or continuation")
            seen.update((name, before["stack"][name]["started_at"]) for name in SERVICES)
        require(frozen_context(plan["frozen_model"]["binding"]["bundle_path"]) == plan["frozen_model"], "Frozen model/context changed during collection")
        require(file_hash(study / "study.json") == record["plan_sha256"], "Original preregistration changed")
        record["database_after_cleanup"] = database_state()
        require(record["database_after_cleanup"] == EXPECTED_DB, "Final database cleanup differs from baseline")
        record["status"] = "completed"
    except BaseException as error:
        record.update(status="interrupted" if isinstance(error, KeyboardInterrupt) else "failed", error=str(error))
        raise
    finally:
        record["finished_at_utc"] = utc()
        # A hard failure before creating source files remains visibly unsealed.
        save_collection(study, record, seal=(study / "collection-sources.zip").exists() and (study / "historical-context.json").exists())
        if not LOCK.exists():
            release_batch(study)
        print(json.dumps({"status": record["status"], "completed_sessions": len(record["sessions"])}), flush=True)
    return record


def verify_collection(study, proof):
    study = Path(study).resolve()
    require(not LOCK.exists() and not BATCH_LOCK.exists(), "Active/interrupted measurement owns the environment")
    plan, spec = load_plan(study, proof)
    record = read(study / "collection.json")
    require(record["schema"] == "bank-fault-collection/1.0" and record["status"] == "completed" and len(record["sessions"]) == 6, "Complete six-session collection required")
    require(record["plan_sha256"] == file_hash(study / "study.json") and record["design"] == plan["design"], "Collection plan binding changed")
    require(record["preregistration_proof"]["sha256"] == file_hash(proof), "Preregistration evidence changed")
    checksums = read(study / "collection-seal.json")["files_sha256"]
    require(set(checksums) == set(collection_files(record)), "Incomplete collection seal inventory")
    for name, checksum in checksums.items():
        file = (study / name).resolve()
        require(file.is_relative_to(study) and file_hash(file) == checksum, "Collection seal mismatch: "+name)
    require(digest(record["source"]["files_sha256"]) == record["source"]["fingerprint"], "Collection source fingerprint differs")
    with zipfile.ZipFile(study / "collection-sources.zip") as archive:
        require(archive.testzip() is None and set(archive.namelist()) == set(record["source"]["files_sha256"]), "Collection source archive inventory differs")
        require(all(hashlib.sha256(archive.read(name)).hexdigest() == value for name, value in record["source"]["files_sha256"].items()), "Collection source archive content differs")
    history = historical_context(plan["frozen_model"]["binding"]["bundle_path"], record["previous_test_features"])
    require(history == read(study / "historical-context.json"), "Historical inputs changed")
    seen, contexts, runs = {tuple(item) for item in history["processes"]}, [], []
    for row, item in zip(plan["design"], record["sessions"]):
        require(all(item[key] == value for key, value in row.items()), "Collected session differs from design")
        run = Path(item["run_path"]).resolve()
        require(run.is_relative_to(RUNS.resolve()), "Run path escaped experiment directory")
        document = read(run / "manifest.json")
        require(document["config"] == config_for(spec, row, study.name), "Measured config differs from preregistration")
        require(file_hash(run / "manifest.json") == item["manifest_sha256"] and file_hash(run / "seal.json") == item["seal_sha256"], "Raw source binding changed")
        base = validate(run)
        require(base["integrity_passed"] and base["quality_passed"] and base["status"] == "completed", "Incomplete or invalid raw session")
        specific = audit_http(document["config"], document, read_jsonl(run / "requests.jsonl"), read(run / "labels/fault-receipt.json"))
        require(specific["passed"] and specific == read(study / f"fault-quality-{row['ordinal']:02d}.json"), "Fault HTTP/receipt evidence changed")
        before, after = (read(study / f"context-{row['ordinal']:02d}-{suffix}.json") for suffix in ("before", "after"))
        require(all({name: value["image_id"] for name, value in context["stack"].items()} == record["stack_images"] for context in (before, after)), "Infrastructure images changed")
        check_stack(before["stack"], plan["frozen_model"]["application_images"], seen)
        seen.update((name, before["stack"][name]["started_at"]) for name in SERVICES)
        require(document["source"]["fingerprint"] == record["source"]["fingerprint"], "Measured source changed within collection")
        require(document["capture_start_unix_ns"] >= iso_ns(plan["frozen_model"]["binding"]["frozen_at_utc"]), "Test predates model freezing")
        require(disjoint_capture(document, history), "Test capture overlaps historical inputs")
        require(document["config"]["lifecycle_group"] not in history["groups"], "Historical lifecycle group reused")
        contexts.append(({**row, "condition": "fresh"}, before, after, document))
        runs.append(run)
    audit = audit_contexts(contexts, SERVICES)
    require(audit["test_lifecycle_groups"] == 6 and audit["verified_reused_pairs"] == 0, "Expected six fresh test lifecycle groups")
    require(record["database_before"] == record["database_after_cleanup"] == EXPECTED_DB, "Database cleanup evidence invalid")
    return {"passed": True, "runs": [str(run) for run in runs], "context_audit": audit,
        "plan_sha256": record["plan_sha256"], "collection_sha256": file_hash(study / "collection.json"),
        "collection_seal_sha256": file_hash(study / "collection-seal.json")}


def recover_study(study):
    study = Path(study).resolve()
    require(BATCH_LOCK.exists(), "No interrupted fault study lock")
    owner = read(BATCH_LOCK)
    require(Path(owner["study_path"]).resolve() == study, "Fault lock belongs to another study")
    pid = int(owner["pid"])
    if os.name == "nt":
        alive = command("powershell", "-NoProfile", "-Command", f"if (Get-Process -Id {pid} -ErrorAction SilentlyContinue) {{ Write-Output 'alive' }}") == "alive"
    else:
        try:
            os.kill(pid, 0)
            alive = True
        except ProcessLookupError:
            alive = False
    require(not alive, "Recorded study process is still alive; recovery refused")
    if (study / "collection.json").exists():
        record = read(study / "collection.json")
    else:
        require(not LOCK.exists(), "Unknown active run without a collection journal")
        record = {"schema": "bank-fault-collection/1.0", "status": "interrupted", "owner_pid": pid,
            "design": read(study / "study.json")["design"], "sessions": [],
            "plan_sha256": file_hash(study / "study.json"), "error": "Process stopped before the first journal write"}
    require(record["owner_pid"] == pid, "Recovery owner mismatch")
    if record["status"] == "completed" and (study / "collection-seal.json").exists():
        require(not LOCK.exists(), "A completed collection cannot own an active run")
        checksums = read(study / "collection-seal.json")["files_sha256"]
        require(set(checksums) == set(collection_files(record)), "Completed collection seal inventory is incomplete")
        require(all((study / name).resolve().is_relative_to(study) and file_hash(study / name) == value for name, value in checksums.items()), "Completed collection seal mismatch")
        require(read(BATCH_LOCK) == owner, "Fault lock ownership changed during recovery")
        BATCH_LOCK.unlink()
        checked = verify_collection(study, record["preregistration_proof"]["path"])
        return {"status": "completed", "completed_sessions": len(record["sessions"]), "accepted_for_evaluation": checked["passed"]}
    if LOCK.exists():
        active = Path(record["active_run_path"]).resolve()
        require(Path(read(LOCK)["run_path"]).resolve() == active and read(LOCK)["pid"] == pid, "Active run ownership mismatch")
        recover(active)
        require(not LOCK.exists(), "Run recovery did not release its lock")
    record.update(status="interrupted", recovered_at_utc=utc(), error="Recovered after process termination; partial collection is not accepted")
    save_collection(study, record, seal=(study / "collection-sources.zip").exists() and (study / "historical-context.json").exists())
    require(read(BATCH_LOCK) == owner, "Fault lock ownership changed during recovery")
    BATCH_LOCK.unlink()
    return {"status": "interrupted", "completed_sessions": len(record["sessions"]), "accepted_for_evaluation": False}
