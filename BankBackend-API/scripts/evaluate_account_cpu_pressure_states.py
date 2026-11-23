"""Replay the Account CPU early indication and confirmation on sealed archives."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ml_live import validation as live
from scripts.evaluate_account_cpu_threshold import (
    ROLES, calibration, check_role, matched_event, protocol, read_sealed, score_windows, study_ancestry, write_sealed,
)
from scripts.evaluate_account_cpu_repeat import CONTEXT, WIDTH
from scripts.evaluate_r2_confirmation import load_cpu_study


STATES = ("clear", "early", "confirmed", "unknown")
PRESSURE = {"early", "confirmed"}
PHASES = ("healthy", "intervention", "boundary", "recovery")


def pressure_state(decisions):
    early = decisions["zero_account_pressure"]
    confirmed = decisions["positive_account_pressure"]
    live.require((early is None) == (confirmed is None) and (confirmed is not True or early is True),
                 "Account thresholds returned incompatible decisions")
    if early is None:
        return "unknown"
    if confirmed is True:
        return "confirmed"
    return "early" if early is True else "clear"


def consecutive(windows, states):
    episodes = []
    for window in windows:
        if window["state"] not in states:
            continue
        if not episodes or episodes[-1][-1]["index"] + 1 != window["index"]:
            episodes.append([])
        episodes[-1].append(window)
    return episodes


def summarize(sessions, phase, *, after_minute=False):
    by_session = [[w for w in session["windows"] if w["phase"] == phase
                   and (not after_minute or w["cpu"]["context"] == CONTEXT)] for session in sessions]
    counts = Counter(window["state"] for windows in by_session for window in windows)
    pressure = [episode for windows in by_session for episode in consecutive(windows, PRESSURE)]
    confirmed_episodes = sum(any(w["state"] == "confirmed" for w in episode) for episode in pressure)
    confirmation_series = sum(len(consecutive(windows, {"confirmed"})) for windows in by_session)
    seconds = sum(counts.values()) * (WIDTH // 10**9)
    early_only_episodes = len(pressure) - confirmed_episodes
    return {"windows": sum(counts.values()), "exposure_seconds": seconds,
            "states": {state: counts[state] for state in STATES},
            "pressure_episodes": len(pressure), "early_only_pressure_episodes": early_only_episodes,
            "pressure_episodes_with_confirmation": confirmed_episodes, "confirmation_series": confirmation_series,
            "early_only_episodes_per_hour": early_only_episodes * 3600 / seconds if seconds else None,
            "confirmation_series_per_hour": confirmation_series * 3600 / seconds if seconds else None}


def summarize_event(windows, active_unix_ns):
    def hit(window):
        return {"index": window["index"], "state": window["state"],
                "delivery_seconds": (window["delivered_unix_ns"] - active_unix_ns) / 10**9}

    episodes = consecutive(windows, PRESSURE)
    first_signal = next((w for w in windows if w["state"] in PRESSURE), None)
    first_confirmation = next((w for w in windows if w["state"] == "confirmed"), None)
    both = first_signal is not None and first_confirmation is not None
    return {"first_pressure_signal": hit(first_signal) if first_signal is not None else None,
            "first_confirmation": hit(first_confirmation) if first_confirmation is not None else None,
            "early_lead_seconds": ((first_confirmation["delivered_unix_ns"] - first_signal["delivered_unix_ns"]) / 10**9
                                   if both else None),
            "same_pressure_episode": first_confirmation in episodes[0] if both else None,
            "pressure_episodes": [
                {"first": episode[0]["index"], "last": episode[-1]["index"],
                 "first_confirmation": next((hit(w) for w in episode if w["state"] == "confirmed"), None)}
                for episode in episodes],
            "windows": [{**hit(w), "persistent_score": w["cpu"]["persistent_score"]} for w in windows]}


def study_rows(path, fit, seen, *, freeze_time=None):
    path, plan, _ = protocol(path)
    live.require(plan["identities"] == fit["identities"], "The frozen Account inference differs")
    bindings, sessions = [], []
    for binding, _, archived in load_cpu_study(path):
        run = Path(archived["run"])
        manifest = live.read(run / "manifest.json")
        live.require(run not in seen and manifest["config"]["partition"] == "development_only"
                     and archived["target"] == "bank-account"
                     and (freeze_time is None or manifest["created_at_utc"] > freeze_time),
                     "An Account archive is duplicate, ineligible or too old")
        seen.add(run)
        bindings.append(binding)
        archived["windows"] = [{**w, "state": pressure_state(w["decisions"])} for w in score_windows(archived, fit)]
        sessions.append(archived)
    live.require(bindings and all(binding == bindings[0] for binding in bindings), "Study archive bindings differ")
    return bindings[0], sessions


def events_in(sessions, group, frozen_threshold):
    pairs = {}
    for session in sessions:
        pair = pairs.setdefault(session["pair_id"], {})
        condition = session["condition"]
        live.require(condition not in pair, "A registered pair contains a duplicate condition")
        pair[condition] = session
    events, legacy = [], []
    for pair in pairs.values():
        live.require(pair.keys() == {"control", "treatment"}, "The matched Account pair is incomplete")
        t = pair["treatment"]
        base = {"cohort": group, **matched_event(pair["control"], t, frozen_threshold)}
        window = [w for w in t["windows"] if w["phase"] == "intervention"]
        events.append({**base, **summarize_event(window, t["first_confirmed_hit_ns"])})
        legacy.append(base)
    return events, legacy


def group_summary(sessions, events):
    return {"sessions": len(sessions),
            "phases": {phase: summarize(sessions, phase) for phase in PHASES},
            "healthy_after_first_minute": summarize(sessions, "healthy", after_minute=True),
            "event_counts": {"total": len(events),
                             "with_pressure_signal": sum(e["first_pressure_signal"] is not None for e in events),
                             "with_confirmation": sum(e["first_confirmation"] is not None for e in events),
                             "with_early_lead_in_same_episode": sum(e["early_lead_seconds"] is not None
                                 and e["early_lead_seconds"] > 0 and e["same_pressure_episode"] for e in events)},
            "events": events}


def evaluate(rule_path, reference_path, historical):
    rule, rule_sha = read_sealed(rule_path)
    reference, reference_sha = read_sealed(reference_path)
    fit = rule["calibration"]
    live.require(rule["schema"] == "bank-account-positive-pressure-threshold/1.0"
                 and reference["schema"] == "bank-account-positive-pressure-validation/1.0"
                 and reference["rule_sha256"] == rule_sha and reference["rule"] == rule
                 and calibration(fit["study"]) == fit, "Reference threshold or result binding differs")
    seen, sessions, events, legacy, sources = set(), [], [], [], {}
    for role in ROLES:
        before = reference["cohorts"][role]
        path, plan, _ = protocol(before["study"])
        check_role(plan, role)
        origin, _, sha, _ = study_ancestry(path)
        live.require({"study": str(origin), "protocol_sha256": sha} == rule["registrations"][role],
                     "Validation study was outside the original registration")
        binding, rows = study_rows(path, fit, seen, freeze_time=rule["frozen_at_utc"])
        live.require(binding == before["binding"], "Reference study binding differs")
        sessions.extend(rows)
        sources[role] = {"study": str(path), "binding": binding}
        if role != "nominal":
            found, old = events_in(rows, role, fit["frozen_threshold"])
            events.extend(found)
            legacy.extend(old)
    main = group_summary(sessions, events)
    healthy = main["healthy_after_first_minute"]
    prior = reference["healthy_after_first_minute"]["decisions"]
    live.require(legacy == reference["events"] and healthy["windows"] == reference["healthy_after_first_minute"]["windows"]
                 and healthy["states"]["confirmed"] == prior["positive_account_pressure"]["alarm"]
                 and healthy["states"]["early"] + healthy["states"]["confirmed"] == prior["zero_account_pressure"]["alarm"]
                 and healthy["states"]["unknown"] == prior["zero_account_pressure"]["unknown"]
                 and healthy["pressure_episodes"] == prior["zero_account_pressure"]["episodes"]
                 and healthy["confirmation_series"] == prior["positive_account_pressure"]["episodes"],
                 "Two-state comparison differs from the sealed threshold replay")
    supplemental = {}
    for item in historical:
        path, plan, _ = protocol(item)
        live.require(plan.get("account_cpu_repeat") is True and plan["created_at_utc"] < rule["frozen_at_utc"],
                     "The supplemental study must be an older Account quota repeat")
        binding, rows = study_rows(path, fit, seen)
        found, _ = events_in(rows, path.name, fit["frozen_threshold"])
        supplemental[path.name] = {"study": str(path), "binding": binding,
                                  "quota_us": plan.get("account_cpu_quota_us", live.ACCOUNT_CPU_CASE["quota_us"]),
                                  **group_summary(rows, found)}
    return {"schema": "bank-account-cpu-pressure-states/1.0", "evaluator_sha256": live.hashed(__file__),
            "reference": {"rule_sha256": rule_sha, "evaluation_sha256": reference_sha},
            "policy": {"target": "bank-account", "context": CONTEXT, "early_above_sn_per_sn": 0.0,
                       "confirmed_above_sn_per_sn": fit["candidate_threshold"],
                       "before_context": "existing frozen Account CPU decision",
                       "missing_scores": "unknown", "series": "consecutive qualifying windows within one capture"},
            "primary": {"sources": sources, **main}, "historical": supplemental}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rule", required=True, type=Path)
    parser.add_argument("--reference-result", required=True, type=Path)
    parser.add_argument("--historical-study", action="append", default=[], type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    report = evaluate(args.rule, args.reference_result, args.historical_study)
    checksum = write_sealed(args.output, report)
    print(json.dumps({"output": str(args.output), "sha256": checksum,
                      "healthy": report["primary"]["healthy_after_first_minute"],
                      "events": report["primary"]["event_counts"],
                      "historical": {name: group["event_counts"] for name, group in report["historical"].items()}}))
