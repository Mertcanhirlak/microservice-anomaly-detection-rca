"""Continue a sealed Account CPU study after a supported, verified technical failure."""

import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.protocol import atomic_json, build_plan, digest, load_config
from ml_live import preconditioning, validation as live
from scripts.continue_independent_http import fresh_seed, verify_capture


CALIBRATION_FILES = ("account-pressure-calibration.json", "account-pressure-calibration-seal.json")
QUOTA_SOURCE = "experiments/cpu_quota.py"


def transport_timeouts(run, audit):
    cpu = audit["cpu"]
    observation = live.read(run / "labels/cpu-observation.json")
    start = observation["active"]["observed_unix_ns"]
    end = observation["release_started_unix_ns"]
    invalid = set(cpu["invalid_sequences"])
    requests = list(live.lines(run / "requests.jsonl"))
    losses = [r for r in requests if r["seq"] in invalid]
    live.require(not audit["passed"] and cpu["errors"] == ["unexpected_request_or_response"]
                 and audit["base"]["integrity_passed"] and audit["base"]["quality_passed"]
                 and audit["counter"]["passed"] and audit["replay"]["passed"] and not audit["issues"]
                 and audit["live_status"] == "completed_session" and losses
                 and not any(r["outcome"] == "generator_drop" for r in requests)
                 and {r["seq"] for r in losses} == invalid
                 and all(r["outcome"] == "transport_error" and r["error_type"] == "TimeoutError"
                         and r["http_status"] is None and start <= r["started_unix_ns"] < end for r in losses),
                 "Only otherwise accepted treatment captures with timeouts inside the confirmed dose can be replaced")
    return [{key: row[key] for key in ("seq", "offset_ns", "latency_ns", "error_type")} for row in losses]


def final_counter_read_failure(run, audit, config):
    observation = live.read(run / "labels/cpu-observation.json")
    expected = config["fault"]["quota_us"]
    active, late = (observation[name] for name in ("active", "late"))
    restored, unlimited = (observation[name] for name in ("restored", "unlimited_after"))
    cpu, base = audit["cpu"], audit["base"]
    live.require(not audit["passed"] and base["integrity_passed"] and base["status"] == "failed"
                 and base["errors"] == ["fault_application_not_confirmed"]
                 and cpu["errors"] == ["cpu_observation_incomplete"] and not cpu["invalid_sequences"]
                 and cpu["planned_requests"] == cpu["observed_requests"] == cpu["all_http_status_counts"].get("200")
                 and audit["counter"]["passed"] and audit["replay"]["passed"] and not audit["issues"]
                 and audit["live_status"] == "completed_session"
                 and observation["target"] == config["cpu_target"] and observation["status"] == "failed"
                 and "nominal_at_finish" not in observation
                 and observation.get("error", "").startswith("Could not read local Docker CPU counters: http.client.IncompleteRead:")
                 and active["quota"] == late["quota"] == observation["quota_us"] == expected
                 and restored["quota"] == config["nominal_quota_us"] and unlimited["quota"] is None
                 and active["observed_unix_ns"] < late["observed_unix_ns"] < observation["release_started_unix_ns"]
                 <= restored["observed_unix_ns"] < unlimited["observed_unix_ns"],
                 "A verified final Docker counter-read failure with restored quota is required")
    return {"error": observation["error"],
            "observed_quota_us": expected,
            "counter_delta": {key: late["stats"][key] - active["stats"][key] for key in ("nr_periods", "nr_throttled", "throttled_usec")}}


def counter_retry_only(parent):
    original = (parent / "sources" / QUOTA_SOURCE).read_bytes().replace(b"\r\n", b"\n")
    current = (live.REPO / QUOTA_SOURCE).read_bytes().replace(b"\r\n", b"\n")
    before = b"        except OSError:"
    after = b"        except (OSError, http.client.IncompleteRead):"
    return original.count(before) == 1 and original.replace(before, after) == current


def nominal_dispatch_losses(run, audit, config):
    cpu, base = audit["cpu"], audit["base"]
    requests = list(live.lines(run / "requests.jsonl"))
    drops = [row for row in requests if row["outcome"] == "generator_drop"]
    bound = config["max_dispatch_lag_ms"] * 10**6
    live.require(config["fault"] is None and not audit["passed"]
                 and base["integrity_passed"] and base["status"] == "failed"
                 and base["errors"] == ["load_generator_dropped_requests"]
                 and cpu["errors"] == ["unexpected_request_or_response"] and drops
                 and sorted(row["seq"] for row in drops) == sorted(cpu["invalid_sequences"])
                 and len(requests) == cpu["planned_requests"] == cpu["observed_requests"]
                 and all(row["reason"] == "dispatch_lag" and row["dispatch_lag_ns"] > bound for row in drops)
                 and all(row["outcome"] == "generator_drop"
                         or (row["outcome"] == "http" and row["http_status"] == 200) for row in requests)
                 and audit["counter"]["passed"] and audit["replay"]["passed"] and not audit["issues"]
                 and audit["live_status"] == "completed_session", "Only verified nominal dispatch losses can be replaced")
    return [{key: row[key] for key in ("seq", "offset_ns", "dispatch_lag_ns", "dispatch_timing")} for row in drops]


def register_continuation(path):
    parent = live.confined(path)
    live.no_observer()
    plan, state = (live.read(parent / name) for name in ("protocol.json", "state.json"))
    protocol_sha, state_sha = (live.hashed(parent / name) for name in ("protocol.json", "state.json"))
    nominal = plan.get("account_cpu_nominal") is True
    live.require((nominal or plan.get("account_cpu_repeat") is True) and state["status"] == "failed"
                 and live.read(parent / "protocol-seal.json")["protocol_sha256"] == protocol_sha
                 and not state.get("active_run") and not state.get("active_phase")
                 and not live.process_alive(state["owner"]["pid"])
                 and not any(lock.exists() for lock in (live.LOCK, live.BATCH_LOCK, live.session_binding.GRANT)),
                 "An inactive, clean Account CPU study with a recorded failure is required")
    records = state["sessions"]
    failed = len(records)
    condition = "control" if nominal else "treatment"
    live.require(0 < failed <= len(plan["rows"]) and records[-1]["condition"] == condition
                 and all(row["audit"]["passed"] for row in records[:-1]) and state["startup_check"]["audit"]["passed"],
                 "The final record must be a supported failure after a technically valid prefix")
    first_replacement = failed - 1 if nominal else (failed - 1) // 2 * 2
    replacement_count = 1 if nominal else 2
    sources = live.current_source()
    changed = {name for name in sources.keys() | plan["sources"].keys() if sources.get(name) != plan["sources"].get(name)}
    live.require(changed <= {"ml_live/validation.py", QUOTA_SOURCE}
                 and (QUOTA_SOURCE not in changed or counter_retry_only(parent))
                 and all(live.hashed(parent / "sources" / name) == sha for name, sha in plan["sources"].items()),
                 "Workload, inference, or original source copies differ")
    verify_capture(parent, plan, state["startup_check"], plan["startup_check"])
    for record, registered in zip(records[:-1], plan["rows"][:failed - 1], strict=True):
        verify_capture(parent, plan, record, registered)
    run = verify_capture(parent, plan, records[-1], plan["rows"][failed - 1])
    audit = records[-1]["audit"]
    if nominal:
        evidence = {"reason": "nominal_dispatch_losses", "dispatch_drops": nominal_dispatch_losses(
            run, audit, load_config(parent / f"session-{failed:03d}.json"))}
    elif audit["cpu"]["errors"] == ["cpu_observation_incomplete"]:
        evidence = {"reason": "final_counter_read_failure", "counter_read": final_counter_read_failure(
            run, audit, load_config(parent / f"session-{failed:03d}.json"))}
    else:
        evidence = {"reason": "treatment_timeouts", "timeouts": transport_timeouts(run, audit)}
    calibration_files = () if nominal else CALIBRATION_FILES
    if calibration_files:
        fit, fit_seal = (parent / name for name in calibration_files)
        live.require(live.hashed(fit) == live.read(fit_seal)["sha256"], "Frozen calibration seal differs")
    replacement = plan["rows"][first_replacement:first_replacement + replacement_count]
    ordinals = {row["ordinal"] for row in replacement}
    seed = fresh_seed(replacement[0]["ordinal"])
    destination = live.STUDIES / f"account-cpu-retry-{protocol_sha[:12]}"
    live.require(not destination.exists() and destination.resolve().parent == live.STUDIES.resolve()
                 and live.hashed(parent / "state.json") == state_sha, "Continuation already exists or parent state changed")

    with tempfile.TemporaryDirectory(prefix=".account-cpu-retry-", dir=live.STUDIES) as tmp:
        namespace = Path(tmp) / destination.name
        study = namespace / parent.name
        study.mkdir(parents=True)
        for row in [plan["startup_check"], *plan["rows"]]:
            ordinal = row["ordinal"]
            config, prep = (study / f"{kind}-{ordinal:03d}.json" for kind in ("session", "preconditioning"))
            live.require(live.hashed(parent / config.name) == row["config_sha256"]
                         and live.hashed(parent / prep.name) == row["preconditioning_sha256"], "Original configuration differs")
            if ordinal in ordinals:
                row["seed"] = seed
                atomic_json(config, {**live.read(parent / config.name), "seed": seed})
                row.update(config_sha256=live.hashed(config), request_plan_sha256=digest(build_plan(load_config(config))),
                           preconditioning_sha256=preconditioning.register(study, row))
            else:
                shutil.copyfile(parent / config.name, config)
                shutil.copyfile(parent / prep.name, prep)
        for relative in sources:
            source = (live.REPO if relative in changed else parent / "sources") / relative
            target = study / "sources" / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        for name in calibration_files:
            shutil.copyfile(parent / name, study / name)
        tool = Path(__file__).resolve()
        shutil.copyfile(tool, study / "continuation-source.py")
        plan.update(created_at_utc=live.utc(), sources=sources, continuation={
            "parent": str(parent), "protocol_sha256": protocol_sha, "state_sha256": state_sha,
            "accepted_sessions": first_replacement,
            "scope": ("one nominal capture replacement after verified dispatch drops" if nominal else
                      "one whole-pair replacement after a verified technical failure"),
            "archive_namespace": destination.name, "source_changes": sorted(changed),
            "failed_ordinal": failed, "pair_id": replacement[0]["pair_id"], "replacement_seed": seed,
            "tool_sha256": live.hashed(tool), **evidence,
            "excluded": [{key: row[key] for key in ("ordinal", "run_path", "capture_seal_sha256")}
                         for row in records[first_replacement:]],
        })
        atomic_json(study / "protocol.json", plan)
        atomic_json(study / "protocol-seal.json", {"protocol_sha256": live.hashed(study / "protocol.json")})
        inherited = records[:first_replacement]
        live.save_state(study, {"status": "paused", "pause_reason": "registered_account_cpu_pair_replacement",
                                "startup_check": state["startup_check"], "sessions": inherited,
                                "preconditioning": [row["preconditioning"] for row in [state["startup_check"], *inherited]],
                                "attempts": []})
        live.seal_state(study)
        live.verify_plan(study)
        live.require(namespace.resolve().parent.parent == live.STUDIES.resolve(), "Unexpected staging directory")
        namespace.rename(destination)
    return destination / parent.name


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(str(register_continuation(args.study))))
