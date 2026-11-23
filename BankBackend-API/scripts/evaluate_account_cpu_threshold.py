"""Freeze a threshold from nominal development data and score prospectively registered runs."""

import argparse
from collections import Counter
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.protocol import atomic_json
from ml_live import validation as live
from scripts.evaluate_account_cpu_nominal import RESULT as NOMINAL_RESULT, alarm_runs
from scripts.evaluate_account_cpu_repeat import CONTEXT, WIDTH, account_decisions, account_windows, counter_delta, describe
from scripts.evaluate_r2_confirmation import load_cpu_study


POLICIES = ("frozen_account_pressure", "zero_account_pressure", "positive_account_pressure")
ROLES = ("nominal", "mild_a", "mild_b")


def counterpart(path):
    return path.with_name(path.stem + "-seal.json")


def read_sealed(path):
    checksum = live.hashed(path)
    live.require(checksum == live.read(counterpart(path))["sha256"], "Evaluation or threshold seal differs")
    return live.read(path), checksum


def write_sealed(path, report):
    live.require(not path.exists() and not counterpart(path).exists(), "Choose a fresh report path")
    atomic_json(path, report)
    checksum = live.hashed(path)
    atomic_json(counterpart(path), {"sha256": checksum})
    return checksum


def protocol(study):
    path = live.confined(study)
    sha = live.hashed(path / "protocol.json")
    live.require(sha == live.read(path / "protocol-seal.json")["protocol_sha256"], "Study protocol seal differs")
    return path, live.read(path / "protocol.json"), sha


def study_ancestry(study):
    path, plan, current_sha = protocol(study)
    ancestry = []
    while continuation := plan.get("continuation"):
        parent, original, parent_sha = protocol(continuation["parent"])
        live.require(parent_sha == continuation["protocol_sha256"]
                     and live.hashed(parent / "state.json") == continuation["state_sha256"]
                     and original["created_at_utc"] < plan["created_at_utc"], "Continuation ancestry differs")
        ancestry.insert(0, continuation)
        path, plan, current_sha = parent, original, parent_sha
    return path, plan, current_sha, ancestry


def check_role(plan, role):
    if role == "nominal":
        live.require(plan.get("account_cpu_nominal") is True and plan["shadow_policy"] == live.ACCOUNT_CPU_SHADOW,
                     "A sealed nominal Account plan is required")
    else:
        live.require(plan.get("account_cpu_repeat") is True and plan.get("account_cpu_quota_us") == 30000,
                     "A sealed 30,000-us Account repeat is required")


def calibration(study):
    path, plan, protocol_sha = protocol(study)
    check_role(plan, "nominal")
    report, checksum = read_sealed(path / NOMINAL_RESULT)
    live.require(report["binding"]["protocol_sha256"] == protocol_sha and report["identities"] == plan["identities"]
                 and report["shadow_policy"] == live.ACCOUNT_CPU_SHADOW, "Nominal calibration report differs")
    scores = [w["cpu"]["persistent_score"] for session in report["sessions"] for w in session["windows"]
              if w["cpu"]["context"] == CONTEXT]
    current = {w["cpu"]["threshold"] for session in report["sessions"] for w in session["windows"]
               if w["cpu"]["context"] == CONTEXT}
    distribution = describe(scores)
    live.require(len(scores) == report["candidate_context"]["windows"]
                 and distribution == report["candidate_context"]["pressures"]
                 and len(current) == 1 and distribution["decided"], "Nominal calibration inventory differs")
    frozen, = current
    observed_maximum = distribution["max"]
    live.require(0 < observed_maximum < frozen, "No positive threshold below the existing threshold is available")
    return {"study": str(path), "protocol_sha256": protocol_sha, "evaluation_sha256": checksum,
            "windows": len(scores), "pressures": distribution, "frozen_threshold": frozen,
            "candidate_threshold": observed_maximum, "identities": plan["identities"]}


def freeze(calibration_study, studies):
    fit = calibration(calibration_study)
    registrations, seeds = {}, set()
    for role, study in zip(ROLES, studies, strict=True):
        path, plan, sha = protocol(study)
        check_role(plan, role)
        state = live.read(path / "state.json")
        session_seeds = {row["seed"] for row in plan["rows"]}
        live.require(state["status"] == "planned" and not state["sessions"] and not state["attempts"]
                     and plan["identities"] == fit["identities"] and sha != fit["protocol_sha256"]
                     and not session_seeds & seeds, "Evaluation must be fresh and use distinct seeds and the frozen model")
        seeds.update(session_seeds)
        registrations[role] = {"study": str(path), "protocol_sha256": sha}
    return {"schema": "bank-account-positive-pressure-threshold/1.0", "frozen_at_utc": live.utc(),
            "selection": "strictly above the maximum decided score from nominal development windows after minute one",
            "calibration": fit, "registrations": registrations,
            "assessment": {"healthy_scope": "full nominal captures and healthy windows from matched studies",
                           "event_scope": "fully contained intervention windows in new matched 30,000-us captures",
                           "compare": ["nominal alarm episodes", "captured events", "first alarm delivery time"]}}


def score_windows(archived, fit):
    scored = []
    for row in account_windows(archived):
        cpu = row["cpu"]
        live.require(cpu["context"] != CONTEXT or cpu["threshold"] == fit["frozen_threshold"],
                     "Live Account CPU threshold differs from the preregistration")
        positive = account_decisions(cpu, fit["candidate_threshold"])
        zero = account_decisions(cpu, 0.0)
        scored.append({**row, "decisions": {"frozen_account_pressure": cpu["alarm"],
                                          "zero_account_pressure": zero["candidate_account_pressure"],
                                          "positive_account_pressure": positive["candidate_account_pressure"]}})
    return scored


def healthy_summary(sessions, *, after_minute=False):
    series = [[w for w in s["windows"] if w["phase"] == "healthy" and (not after_minute or w["cpu"]["context"] == CONTEXT)]
              for s in sessions]
    windows = [w for items in series for w in items]
    seconds = len(windows) * (WIDTH // 10**9)
    decisions = {}
    for policy in POLICIES:
        counts = Counter(w["decisions"][policy] for w in windows)
        episodes = sum(len(alarm_runs(items, policy)) for items in series)
        decisions[policy] = {"alarm": counts[True], "unknown": counts[None], "clear": counts[False],
                             "episodes": episodes, "episodes_per_hour": episodes * 3600 / seconds if seconds else None}
    return {"windows": len(windows), "seconds": seconds, "decisions": decisions,
            "pressures": describe([w["cpu"]["persistent_score"] for w in windows])}


def matched_event(control, treatment, frozen_threshold):
    active = treatment["first_confirmed_hit_ns"]
    windows = [w for w in treatment["windows"] if w["phase"] == "intervention"]
    live.require(active is not None and windows and control["comparison_requests"] == treatment["comparison_requests"]
                 and control["case"] == treatment["case"], "Matched Account intervention differs")
    first = {}
    for policy in POLICIES:
        hit = next((w for w in windows if w["decisions"][policy] is True), None)
        first[policy] = {"index": hit["index"], "delivery_seconds": (hit["delivered_unix_ns"] - active) / 10**9} if hit else None
    p95 = treatment["comparison_p95_ms"]
    nominal = control["comparison_p95_ms"]
    errors = treatment["comparison_errors"]
    requests = treatment["comparison_requests"]
    physical = counter_delta(treatment, [w["index"] for w in windows])
    scores = describe([w["cpu"]["persistent_score"] for w in windows])
    return {"pair_id": treatment["pair_id"], "nominal_run": control["run"], "treatment_run": treatment["run"],
            "nominal_p95_ms": nominal, "treatment_p95_ms": p95,
            "nominal_http_non_200": control["comparison_errors"], "treatment_http_non_200": errors,
            "comparison_requests_per_session": requests,
            "application_effect_screen": (p95 >= 250 and p95 / nominal >= 2) or errors / requests >= .01,
            "counter_interval": physical, "scores": scores, "first_alarm": first,
            "weak_pressure_event": (physical["throttled_periods"] > 0 and scores["max"] is not None
                                    and scores["max"] <= frozen_threshold),
            "decisions": {policy: {"alarm": sum(w["decisions"][policy] is True for w in windows),
                                   "unknown": sum(w["decisions"][policy] is None for w in windows)} for policy in POLICIES}}


def evaluate(rule, studies):
    fit = rule["calibration"]
    live.require(rule["schema"] == "bank-account-positive-pressure-threshold/1.0" and calibration(fit["study"]) == fit,
                 "Threshold calibration differs")
    cohorts, sessions, events, captures, seeds = {}, [], [], set(), set()
    for role, study in zip(ROLES, studies, strict=True):
        origin, _, origin_sha, ancestry = study_ancestry(study)
        live.require({"study": str(origin), "protocol_sha256": origin_sha} == rule["registrations"][role],
                     "A study differs from the frozen evaluation registry")
        path, plan, _ = protocol(study)
        check_role(plan, role)
        session_seeds = {r["seed"] for r in plan["rows"]}
        live.require(plan["identities"] == fit["identities"] and not session_seeds & seeds, "Validation identities or seeds differ")
        seeds.update(session_seeds)
        records = list(load_cpu_study(path))
        group, pairs = [], {}
        for _, _, archived in records:
            run = Path(archived["run"])
            manifest = live.read(run / "manifest.json")
            live.require(manifest["created_at_utc"] > rule["frozen_at_utc"] and run not in captures
                         and manifest["config"]["partition"] == "development_only", "Capture is duplicate or predates threshold freeze")
            captures.add(run)
            archived["windows"] = score_windows(archived, fit)
            group.append(archived)
            if role != "nominal":
                pairs.setdefault(archived["pair_id"], {})[archived["condition"]] = archived
        cohorts[role] = {"study": str(path), "binding": records[0][0], "continuations": ancestry,
                         "healthy": healthy_summary(group, after_minute=True),
                         "profiles": {profile: healthy_summary([s for s in group if s["case"]["mix"] == profile], after_minute=True)
                                      for profile in dict.fromkeys(s["case"]["mix"] for s in group)}}
        sessions.extend(group)
        events.extend({"cohort": role, **matched_event(pair["control"], pair["treatment"], fit["frozen_threshold"])}
                      for pair in pairs.values())
    weak = [event for event in events if event["weak_pressure_event"]]
    return {"schema": "bank-account-positive-pressure-validation/1.0", "rule": rule,
            "evaluator_sha256": live.hashed(__file__), "cohorts": cohorts,
            "healthy": healthy_summary(sessions), "healthy_after_first_minute": healthy_summary(sessions, after_minute=True),
            "events": events, "captured_events": {policy: sum(e["first_alarm"][policy] is not None for e in events) for policy in POLICIES},
            "weak_pressure": {"events": len(weak), "captured": {
                policy: sum(e["first_alarm"][policy] is not None for e in weak) for policy in POLICIES}}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "evaluate"))
    parser.add_argument("--calibration-study", type=Path)
    parser.add_argument("--rule", type=Path)
    parser.add_argument("--nominal-study", type=Path, required=True)
    parser.add_argument("--mild-study", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if len(args.mild_study) != 2:
        parser.error("Supply the two registered mild studies in order")
    studies = [args.nominal_study, *args.mild_study]
    if args.action == "freeze" and args.calibration_study and args.rule is None:
        report = freeze(args.calibration_study, studies)
        summary = {"candidate_threshold": report["calibration"]["candidate_threshold"]}
    elif args.action == "evaluate" and args.rule and args.calibration_study is None:
        rule, checksum = read_sealed(args.rule)
        report = evaluate(rule, studies)
        report["rule_sha256"] = checksum
        summary = {"captured_events": report["captured_events"], "healthy": report["healthy_after_first_minute"]}
    else:
        parser.error("Freeze with --calibration-study and evaluate with --rule")
    checksum = write_sealed(args.output, report)
    print(json.dumps({"output": str(args.output), "sha256": checksum, **summary}))
