"""Register and validate the unchanged Account CPU indication and confirmation rule."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ml_live import validation as live
from scripts import evaluate_account_cpu_pressure_states as states
from scripts.evaluate_account_cpu_nominal import request_windows
from scripts.evaluate_account_cpu_threshold import (
    calibration, check_role, protocol, read_sealed, study_ancestry, write_sealed,
)


ROLES = ("nominal", "mild")
SCHEMA = "bank-account-cpu-pressure-prospective/1.0"
CONFIRM = "positive_account_pressure"
SIGNAL = "zero_account_pressure"


def source_policy(rule_path, design_path):
    rule_path, design_path = Path(rule_path).resolve(), Path(design_path).resolve()
    rule, rule_sha = read_sealed(rule_path)
    design, design_sha = read_sealed(design_path)
    implementation = live.hashed(states.__file__)
    fit = rule["calibration"]
    policy = design["policy"]
    live.require(rule["schema"] == "bank-account-positive-pressure-threshold/1.0"
                 and design["schema"] == "bank-account-cpu-pressure-states/1.0"
                 and design["reference"]["rule_sha256"] == rule_sha
                 and design["evaluator_sha256"] == implementation
                 and policy["target"] == "bank-account" and policy["context"] == states.CONTEXT
                 and policy["early_above_sn_per_sn"] == 0.0
                 and policy["confirmed_above_sn_per_sn"] == fit["candidate_threshold"]
                 and calibration(fit["study"]) == fit, "Source policy or its implementation differs")
    return {
        "threshold_rule": {"path": str(rule_path), "sha256": rule_sha},
        "archived_design": {"path": str(design_path), "sha256": design_sha},
        "implementation_sha256": implementation, "policy": policy, "fit": fit,
    }


def freeze(rule_path, design_path, studies):
    source = source_policy(rule_path, design_path)
    prior, _ = read_sealed(design_path)
    prior_paths = [item["study"] for item in prior["primary"]["sources"].values()]
    prior_paths.extend(item["study"] for item in prior["historical"].values())
    used_seeds = {row["seed"] for path in prior_paths for row in protocol(path)[1]["rows"]}
    registered = {}
    for role, study in zip(ROLES, studies, strict=True):
        path, plan, checksum = protocol(study)
        check_role(plan, role)
        state = live.read(path / "state.json")
        seeds = {row["seed"] for row in plan["rows"]}
        live.require(len(plan["rows"]) == 4 and plan["identities"] == source["fit"]["identities"]
                     and state["status"] == "planned" and not state["sessions"] and not state["attempts"]
                     and not used_seeds & seeds and not plan.get("continuation"),
                     "Validation requires fresh model-bound sessions and distinct seeds")
        used_seeds.update(seeds)
        registered[role] = {"study": str(path), "protocol_sha256": checksum}
    return {"schema": SCHEMA, "frozen_at_utc": live.utc(), "source": source, "registrations": registered,
            "criteria": {
                "comparison": "confirmation must match the fixed positive threshold; pressure indication must match the zero threshold",
                "healthy": "report early-only episodes and confirmation series in both nominal workload profiles",
                "intervention": "use fully contained windows, describe counter evidence and HTTP separately, count leads within the same pressure episode",
                "unknown": "count explicitly and close the current pressure episode",
            }}


def equivalent_decisions(sessions, events):
    for session in sessions:
        for window in session["windows"]:
            signal = window["decisions"][SIGNAL]
            confirmation = window["decisions"][CONFIRM]
            expected = None if window["state"] == "unknown" else window["state"] in states.PRESSURE
            confirmed = None if window["state"] == "unknown" else window["state"] == "confirmed"
            live.require(signal is expected and confirmation is confirmed, "Window differs from the fixed comparators")
    for event in events:
        for key, original in (("first_pressure_signal", SIGNAL), ("first_confirmation", CONFIRM)):
            hit = event[key]
            live.require((None if hit is None else {"index": hit["index"], "delivery_seconds": hit["delivery_seconds"]})
                         == event["first_alarm"][original], "First alarm differs from the fixed comparator")


def nominal_http(session):
    windows = session["windows"]
    total, http_by_window = request_windows(Path(session["run"]), len(windows), session["case"]["rate"])
    return {"run": session["run"], "mix": session["case"]["mix"], **total,
            "nonclear_windows": [
                {"index": w["index"], "state": w["state"], "context": w["cpu"]["context"],
                 "persistent_score": w["cpu"]["persistent_score"], "application_alarm": w["signals"]["application"],
                 "r2_alarm": w["signals"]["r2"], **http_by_window[w["index"]]}
                for w in windows if w["state"] != "clear"
            ]}


def evaluate(frozen, studies):
    source = frozen["source"]
    fit = source["fit"]
    live.require(frozen["schema"] == SCHEMA and source == source_policy(source["threshold_rule"]["path"],
                     source["archived_design"]["path"]), "Preregistered validation policy differs")
    seen, seeds, cohorts, all_sessions, events = set(), set(), {}, [], []
    for role, study in zip(ROLES, studies, strict=True):
        root, _, root_sha, ancestry = study_ancestry(study)
        live.require({"study": str(root), "protocol_sha256": root_sha} == frozen["registrations"][role],
                     "Validation archive is outside the registration")
        path, plan, _ = protocol(study)
        check_role(plan, role)
        session_seeds = {row["seed"] for row in plan["rows"]}
        live.require(not seeds & session_seeds, "Validation cohorts share a seed")
        seeds.update(session_seeds)
        binding, sessions = states.study_rows(path, fit, seen, freeze_time=frozen["frozen_at_utc"])
        new_events, _ = states.events_in(sessions, role, fit["frozen_threshold"]) if role == "mild" else ([], [])
        cohort = {"study": str(path), "binding": binding, "continuations": ancestry,
                  **states.group_summary(sessions, new_events)}
        if role == "nominal":
            cohort["profiles"] = {
                mix: states.summarize([s for s in sessions if s["case"]["mix"] == mix], "healthy", after_minute=True)
                for mix in dict.fromkeys(s["case"]["mix"] for s in sessions)
            }
            cohort["http"] = [nominal_http(s) for s in sessions]
        cohorts[role] = cohort
        all_sessions.extend(sessions)
        events.extend(new_events)
    live.require(len(all_sessions) == 8 and len(events) == 2, "Validation session inventory differs")
    equivalent_decisions(all_sessions, events)
    weak = [event for event in events if event["weak_pressure_event"]]
    return {"schema": "bank-account-cpu-pressure-prospective-result/1.0", "registration": frozen,
            "evaluator_sha256": live.hashed(__file__), "cohorts": cohorts,
            "combined": states.group_summary(all_sessions, events),
            "weak_pressure": {"events": len(weak),
                              "with_pressure_signal": sum(e["first_pressure_signal"] is not None for e in weak),
                              "with_confirmation": sum(e["first_confirmation"] is not None for e in weak),
                              "with_early_lead_in_same_episode": sum(e["early_lead_seconds"] is not None
                                  and e["early_lead_seconds"] > 0 and e["same_pressure_episode"] for e in weak)},
            "matches_fixed_comparators": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "evaluate"))
    parser.add_argument("--rule", type=Path)
    parser.add_argument("--design", type=Path)
    parser.add_argument("--registration", type=Path)
    parser.add_argument("--nominal-study", required=True, type=Path)
    parser.add_argument("--mild-study", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    studies = [args.nominal_study, args.mild_study]
    if args.action == "freeze" and args.rule and args.design and args.registration is None:
        result = freeze(args.rule, args.design, studies)
        summary = {"policy": result["source"]["policy"]}
    elif args.action == "evaluate" and args.registration and args.rule is None and args.design is None:
        registration, checksum = read_sealed(args.registration)
        result = evaluate(registration, studies)
        result["registration_sha256"] = checksum
        summary = {"healthy": result["combined"]["healthy_after_first_minute"], "weak_pressure": result["weak_pressure"]}
    else:
        parser.error("Freeze with --rule and --design, then evaluate with --registration")
    checksum = write_sealed(args.output, result)
    print(json.dumps({"output": str(args.output), "sha256": checksum, **summary}))
