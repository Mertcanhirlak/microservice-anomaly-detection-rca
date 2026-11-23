"""Register a new matched pair after a confirmed traffic-dispatch loss."""

import argparse
import json
from pathlib import Path
import secrets
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.protocol import atomic_json, build_plan, digest, load_config
from ml_live import independent_http, preconditioning, validation as live


ARCHIVE_NAMESPACE_REVISION = (
    "61a55004f5308560bbc30026552d99f8226ee1567477ccb3d0de4ac02317faee",
    "890f0547106e25d60d7ccdda871dd763373cf5ed418e94287d41c99e642182c9",
)


def bound_sources(parent, plan):
    original = plan["sources"]
    current = live.current_source()
    changed = {name for name in original.keys() | current.keys() if original.get(name) != current.get(name)}
    runner = "ml_live/validation.py"
    live.require(not changed or (changed == {runner} and (original[runner], current[runner]) == ARCHIVE_NAMESPACE_REVISION),
                 "Only the archive namespace revision may change during continuation")
    for name, sha in original.items():
        live.require(live.hashed(parent / "sources" / name) == sha, "Frozen source copy differs")
    return current, changed


def verify_capture(parent, plan, record, registered):
    live.require(all(record.get(key) == value for key, value in registered.items()),
                 "Stored capture does not match its registered row")
    run = Path(record["run_path"]).resolve()
    runs = (live.REPO / "experiments/runs").resolve()
    live.require(run.parent == runs and live.hashed(run / "seal.json") == record["capture_seal_sha256"]
                 and not live.cpu_study.unresolved(run), "Stored capture is unresolved or its seal changed")
    manifest = live.read(run / "manifest.json")
    ordinal = registered["ordinal"]
    live.require(manifest["cleanup"]["passed"] and manifest["reconciliation"]["passed"]
                 and manifest["config"] == load_config(parent / f"session-{ordinal:03d}.json"),
                 "Stored capture failed cleanup or its configuration differs")
    live.equivalent(live.audit_capture(run, plan), record["audit"])
    prep = Path(record["preconditioning"]["run_path"]).resolve()
    live.require(prep.parent == runs and live.read(prep / "manifest.json")["config"]
                 == load_config(parent / f"preconditioning-{ordinal:03d}.json"), "Preparation configuration differs")
    live.equivalent({"ordinal": ordinal, **preconditioning.inspect(prep)}, record["preconditioning"])
    return run


def dispatch_losses(run, audit, acceptance):
    check = audit["application_fault"]
    drops = sorted((row for row in live.lines(run / "requests.jsonl") if row["outcome"] == "generator_drop"),
                   key=lambda row: row["seq"])
    windows = acceptance["window_count_per_session"]
    counters = audit["counter"]["usable_windows"]
    status = live.read(run / "live/status.json")
    live.require(not audit["passed"] and check["errors"] == ["unexpected_http_or_request_timing"]
                 and drops and check["generator_drops"] == len(drops)
                 and check["invalid_request_sequences"] == [row["seq"] for row in drops]
                 and all(row["reason"] == "dispatch_lag" for row in drops)
                 and audit["base"]["integrity_passed"] and audit["base"]["quality_passed"]
                 and audit["counter"]["passed"] and set(counters) == live.SERVICES
                 and all(count / windows >= acceptance["minimum_counter_window_fraction"] for count in counters.values())
                 and audit["replay"]["passed"] and audit["replay"]["http_source_windows_matched"] == windows
                 and not audit["replay"]["statistics"].get("late_records", 0) and not audit["issues"]
                 and status["epoch"] == 1 and audit["live_status"] == "completed_session"
                 and live.read(run / "manifest.json")["clock_elapsed_difference_ns"]
                 <= acceptance["max_wall_monotonic_drift_seconds"] * 10**9
                 and audit["delivery_lag_seconds"]["max"] <= acceptance["max_delivery_lag_seconds"],
                 "Continuation requires an otherwise clean treatment with only dispatch-lag drops")
    return [{key: row[key] for key in ("seq", "offset_ns", "dispatch_lag_ns")} for row in drops]


def fresh_seed(ordinal):
    used = {config["seed"] for path in live.STUDIES.rglob("session-*.json")
            if type((config := live.read(path)).get("seed")) is int}
    for manifest in (live.REPO / "experiments/runs").glob("*/manifest.json"):
        config = live.read(manifest).get("config", {})
        if type(config.get("seed")) is int:
            used.add(config["seed"])
    while True:
        seed = secrets.randbits(31)
        prep_seed = preconditioning.config_for({"seed": seed, "ordinal": ordinal})["seed"]
        if seed not in used and prep_seed not in used:
            return seed


def register_continuation(parent, failed_ordinal):
    parent = live.confined(parent)
    protocol_sha = live.hashed(parent / "protocol.json")
    live.require(protocol_sha == live.read(parent / "protocol-seal.json")["protocol_sha256"], "Parent protocol seal differs")
    plan = live.read(parent / "protocol.json")
    sources, changed = bound_sources(parent, plan)
    original_state_sha = live.hashed(parent / "state.json")
    state = live.read(parent / "state.json")
    live.no_observer()
    live.require(plan["scope"] == independent_http.SCOPE and state["status"] == "failed"
                 and not state.get("active_run") and not state.get("active_phase")
                 and not live.process_alive(state["owner"]["pid"])
                 and not any(lock.exists() for lock in (live.LOCK, live.BATCH_LOCK, live.session_binding.GRANT)),
                 "Use an inactive, cleaned independent study with a recorded failure")
    attempts = state["sessions"]
    live.require(1 <= failed_ordinal == len(attempts) <= len(plan["rows"])
                 and attempts[-1]["condition"] == "treatment"
                 and all(record["audit"]["passed"] and record["preconditioning"]["passed"] for record in attempts[:-1]),
                 "Only the final, failed treatment of an otherwise accepted prefix can be replaced")
    pair_start = (failed_ordinal - 1) // 2 * 2
    excluded = attempts[pair_start:]
    destination = live.STUDIES / f"retry-{failed_ordinal:03d}-{parent.name.rsplit('-', 1)[-1]}"
    live.require(not destination.exists() and destination.resolve().parent == live.STUDIES.resolve(),
                 "This pair already has a registered replacement or destination is invalid")
    failed_run = verify_capture(parent, plan, attempts[-1], plan["rows"][failed_ordinal - 1])
    drops = dispatch_losses(failed_run, attempts[-1]["audit"], plan["acceptance"])
    for record, row in zip(attempts[:-1], plan["rows"][:failed_ordinal - 1], strict=True):
        verify_capture(parent, plan, record, row)
    first, second = plan["rows"][pair_start:pair_start + 2]
    replacement_seed = fresh_seed(first["ordinal"])
    live.require(live.hashed(parent / "state.json") == original_state_sha, "Parent state changed during review")

    # The basename is part of the frozen lifecycle and comparison group identifiers.
    # Keep it under a separate directory so inherited and untouched configs keep their bytes.
    with tempfile.TemporaryDirectory(prefix=".dispatch-retry-", dir=live.STUDIES) as temporary:
        staged_root = Path(temporary).resolve()
        namespace = staged_root / destination.name
        path = namespace / parent.name
        path.mkdir(parents=True)
        for row in plan["rows"]:
            ordinal = row["ordinal"]
            config = path / f"session-{ordinal:03d}.json"
            prep = path / f"preconditioning-{ordinal:03d}.json"
            live.require(live.hashed(parent / config.name) == row["config_sha256"]
                         and live.hashed(parent / prep.name) == row["preconditioning_sha256"], "Parent configuration changed")
            if ordinal not in (first["ordinal"], second["ordinal"]):
                shutil.copyfile(parent / config.name, config)
                shutil.copyfile(parent / prep.name, prep)
                continue
            row["seed"] = replacement_seed
            replacement = live.read(parent / config.name)
            replacement["seed"] = replacement_seed
            atomic_json(config, replacement)
            row.update(config_sha256=live.hashed(config), request_plan_sha256=digest(build_plan(load_config(config))),
                       preconditioning_sha256=preconditioning.register(path, row))
        for relative in sources:
            source = (live.REPO if relative in changed else parent / "sources") / relative
            target = path / "sources" / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        tool = Path(__file__).resolve()
        shutil.copyfile(tool, path / "continuation-source.py")
        plan.update(created_at_utc=live.utc(), sources=sources, continuation={
            "parent": str(parent), "protocol_sha256": protocol_sha,
            "state_sha256": original_state_sha, "accepted_sessions": pair_start,
            "scope": "one whole-pair replacement after dispatch-lag drops",
            "archive_namespace": destination.name, "archive_source_changes": sorted(changed),
            "failed_ordinal": failed_ordinal, "dispatch_drops": drops, "replacement_seed": replacement_seed,
            "pair_id": first["pair_id"], "tool_sha256": live.hashed(tool),
            "excluded": [{"ordinal": record["ordinal"], "run_path": record["run_path"],
                          "capture_seal_sha256": record["capture_seal_sha256"],
                          "reason": "dispatch_lag" if record is attempts[-1] else "unmatched_partner"}
                         for record in excluded],
        })
        atomic_json(path / "protocol.json", plan)
        atomic_json(path / "protocol-seal.json", {"protocol_sha256": live.hashed(path / "protocol.json")})
        inherited = attempts[:pair_start]
        live.save_state(path, {"status": "paused", "pause_reason": "registered_pair_replacement",
                              "sessions": inherited, "preconditioning": [r["preconditioning"] for r in inherited],
                              "attempts": []})
        live.seal_state(path)
        live.verify_plan(path)
        live.require(staged_root.parent == live.STUDIES.resolve(), "Staging directory escaped the studies directory")
        namespace.rename(destination)
    return destination / parent.name


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", required=True, type=Path)
    parser.add_argument("--failed-ordinal", required=True, type=int)
    args = parser.parse_args()
    print(json.dumps(str(register_continuation(args.study, args.failed_ordinal))))
