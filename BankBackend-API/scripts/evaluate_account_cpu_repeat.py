"""Fit an Account-only pressure candidate on old controls and score fresh pairs."""

import argparse
from collections import Counter
from math import isfinite
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.protocol import atomic_json, percentile
from ml_live import validation as live
from scripts.evaluate_cpu_alarm_coverage import paired_events, read_session, window_summary
from scripts.evaluate_r2_confirmation import load_cpu_study


TARGET = "bank-account"
CONTEXT = "after_first_minute"
WIDTH = 10**10
QUANTILE = .95
CALIBRATION = "account-pressure-calibration.json"
RESULT = "account-pressure-evaluation.json"


def account_windows(archived):
    run = Path(archived["run"])
    for window, entry in zip(archived["windows"], live.lines(run / "live/responses.jsonl"), strict=True):
        response = entry["response"]
        live.require(response["window_index"] == window["index"], "Account window boundaries differ")
        row, = (row for row in response["services"] if row["service"] == TARGET)
        yield {**window, "cpu": row["cpu"]}


def describe(values):
    values = [v for v in values if v is not None]
    live.require(all(type(v) in (int, float) and isfinite(v) and v >= 0 for v in values), "Invalid Account pressure score")
    return {"decided": len(values), "min": min(values, default=None), "p50": percentile(values, .5),
            "p95": percentile(values, .95), "max": max(values, default=None)}


def account_plan(study):
    plan = live.read(study / "protocol.json")
    digest = live.hashed(study / "protocol.json")
    live.require(plan.get("account_cpu_repeat") is True
                 and live.read(study / "protocol-seal.json")["protocol_sha256"] == digest,
                 "A sealed Account repeat protocol is required")
    return plan, digest


def calibrate(study, references):
    plan, protocol_sha = account_plan(study)
    live.require(not live.read(study / "state.json")["sessions"], "Freeze calibration before the first measured pair")
    groups, scores, baseline_thresholds = {}, [], set()
    for reference in references:
        reference = live.confined(reference)
        source = live.read(reference / "protocol.json")
        live.require(reference.name not in groups and source["created_at_utc"] < plan["created_at_utc"]
                     and source["identities"]["cpu_calibration"] == plan["identities"]["cpu_calibration"],
                     "Calibration references must be distinct, older and use the same CPU policy")
        for binding, _, archived in load_cpu_study(reference):
            if archived["condition"] != "control" or archived["case"] != live.ACCOUNT_CPU_CASE:
                continue
            windows = [w for w in account_windows(archived) if w["phase"] == "healthy" and w["cpu"]["context"] == CONTEXT]
            series = [w["cpu"]["persistent_score"] for w in windows]
            baseline_thresholds.update(w["cpu"]["threshold"] for w in windows)
            scores.extend(series)
            groups[reference.name] = {"binding": binding, "run": archived["run"], "capture_seal_sha256": archived["seal_sha256"],
                                      "healthy_after_first_minute_scores": series}
        live.require(reference.name in groups, "An old matched Account control is missing")
    stats = describe(scores)
    live.require(len(baseline_thresholds) == 1 and stats["decided"] and len(groups) == len(references), "Calibration coverage differs")
    baseline, = baseline_thresholds
    cutoff = min(percentile([score for score in scores if score is not None], QUANTILE), baseline)
    return {"schema": "bank-account-pressure-calibration/1.0", "created_at_utc": live.utc(),
            "prospective_protocol_sha256": protocol_sha, "target": TARGET, "context": CONTEXT,
            "calibration_identity": plan["identities"]["cpu_calibration"], "quantile": QUANTILE,
            "baseline_threshold": baseline, "candidate_threshold": cutoff, "reference_windows": len(scores),
            "reference_positive_windows": sum(score is not None and score > cutoff for score in scores),
            "score_distribution": stats, "references": groups, "implementation_sha256": live.hashed(__file__)}


def counter_delta(archived, indices):
    run = Path(archived["run"])
    origin = archived["windows"][0]["end_unix_ns"] - WIDTH
    start, end = origin + indices[0] * WIDTH, origin + (indices[-1] + 1) * WIDTH
    samples = [r for r in live.lines(run / "raw/cpu-counter-samples.jsonl")
               if r["service"] == TARGET and start <= r["read_started_unix_ns"] <= r["observed_unix_ns"] < end]
    live.require(len(samples) >= 2 and len({r["container"] for r in samples}) == 1, "Incomplete Account counter interval")
    first, last = samples[0], samples[-1]
    seconds = (last["observed_unix_ns"] - first["observed_unix_ns"]) / 10**9
    periods = last["counters"]["periods"] - first["counters"]["periods"]
    throttled = last["counters"]["throttled_periods"] - first["counters"]["throttled_periods"]
    live.require(seconds > 0 and periods >= throttled >= 0, "Account counter interval is invalid")
    return {"window_indices": indices, "sample_count": len(samples), "sample_span_seconds": seconds,
            "periods": periods, "throttled_periods": throttled, "throttled_fraction": throttled / periods if periods else None}


def account_decisions(cpu, candidate):
    score = cpu["persistent_score"]
    threshold = candidate if cpu["context"] == CONTEXT else cpu["threshold"]
    return {"frozen_account_pressure": cpu["alarm"],
            "candidate_account_pressure": None if score is None else score > threshold}


def pressure_summary(windows):
    counts = {}
    for policy in ("frozen_account_pressure", "candidate_account_pressure"):
        values = Counter(w["decisions"][policy] for w in windows)
        counts[policy] = {"alarm": values[True], "clear": values[False], "unknown": values[None]}
    return {"windows": len(windows), "pressures": describe([w["cpu"]["persistent_score"] for w in windows]), "decisions": counts}


def pair_details(event, pair, calibration):
    control, treatment = (pair[name] for name in ("control", "treatment"))
    active = event["intervention"]["active_unix_ns"]
    measured = []
    for archived in (control, treatment):
        windows = list(account_windows(archived))
        for w in windows:
            cpu = w["cpu"]
            live.require(cpu["context"] != CONTEXT or cpu["threshold"] == calibration["baseline_threshold"],
                         "Live Account pressure threshold differs from calibration reference")
            w["decisions"] = account_decisions(cpu, calibration["candidate_threshold"])
        measured.append(windows)
    nominal, low = measured
    intervention = [w for w in low if w["phase"] == "intervention"]
    indices = [w["index"] for w in intervention]
    live.require(indices and indices == list(range(indices[0], indices[-1] + 1)), "Intervention windows must be consecutive")
    healthy = [w for w in nominal + low if w["phase"] == "healthy"]
    first_candidate = next((w for w in intervention if w["decisions"]["candidate_account_pressure"] is True), None)
    event["first_candidate_alarm"] = ({"index": first_candidate["index"],
                                      "delivery_seconds": (first_candidate["delivered_unix_ns"] - active) / 10**9}
                                     if first_candidate else None)
    event["healthy_account_pressure"] = pressure_summary(healthy)
    event["nominal_account_pressure_same_interval"] = pressure_summary([nominal[i] for i in indices])
    event["low_quota_account_pressure"] = pressure_summary(intervention)
    event["nominal_counters"] = counter_delta(control, indices)
    event["low_quota_counters"] = counter_delta(treatment, indices)
    return healthy, intervention


def calibration_origin(plan, protocol_sha):
    excluded = []
    while continuation := plan.get("continuation"):
        parent = live.confined(continuation["parent"])
        older, parent_sha = account_plan(parent)
        live.require(parent_sha == continuation["protocol_sha256"]
                     and live.hashed(parent / "state.json") == continuation["state_sha256"]
                     and older["created_at_utc"] < plan["created_at_utc"], "Continuation ancestry differs")
        state = live.read(parent / "state.json")
        attempts = []
        for row in continuation.get("excluded", ()):
            record = state["sessions"][row["ordinal"] - 1]
            live.require(all(record[key] == value for key, value in row.items()), "Excluded capture binding differs")
            attempts.append({**row, "parent_protocol_sha256": parent_sha, "audit_passed": record["audit"]["passed"],
                             "cpu_audit": record["audit"]["cpu"]})
        excluded[0:0] = attempts
        plan, protocol_sha = older, parent_sha
    return protocol_sha, excluded


def verify_calibration(fit, origin, plan, first_capture_utc):
    scores = [score for ref in fit["references"].values() for score in ref["healthy_after_first_minute_scores"]]
    stats = describe(scores)
    threshold = min(stats["p95"], fit["baseline_threshold"]) if stats["decided"] else None
    live.require(fit["schema"] == "bank-account-pressure-calibration/1.0" and fit["target"] == TARGET
                 and fit["context"] == CONTEXT and fit["quantile"] == QUANTILE
                 and fit["prospective_protocol_sha256"] == origin
                 and fit["calibration_identity"] == plan["identities"]["cpu_calibration"]
                 and fit["created_at_utc"] < first_capture_utc
                 and fit["reference_windows"] == len(scores) and fit["score_distribution"] == stats
                 and threshold is not None and fit["candidate_threshold"] == threshold,
                 "The original calibration must predate the first measured capture and match its registered formula")


def evaluate(study, calibration):
    plan, protocol_sha = account_plan(study)
    state = live.read(study / "state.json")
    live.require(state["status"] == "completed" and state["attempts"], "Complete the Account repeat before evaluating")
    origin, excluded = calibration_origin(plan, protocol_sha)
    first_capture = live.read(Path(state["sessions"][0]["run_path"]) / "manifest.json")
    verify_calibration(calibration, origin, plan, first_capture["created_at_utc"])
    rows = list(load_cpu_study(study))
    sessions = [read_session(record, archived, plan["identities"]) for _, record, archived in rows]
    events = paired_events(sessions)
    pairs = {}
    for _, _, archived in rows:
        pairs.setdefault(archived["pair_id"], {})[archived["condition"]] = archived
    healthy, intervention = [], []
    for event in events:
        clear, active = pair_details(event, pairs[event["pair_id"]], calibration)
        healthy.extend(clear)
        intervention.extend(active)
    return {"schema": "bank-account-pressure-evaluation/1.0", "scope": "prospective local development repeat",
            "implementation_sha256": live.hashed(__file__), "binding": rows[0][0],
            "calibration_sha256": live.hashed(study / CALIBRATION), "calibration": {
                name: calibration[name] for name in ("candidate_threshold", "baseline_threshold", "reference_windows",
                                                       "implementation_sha256", "prospective_protocol_sha256")},
            "excluded_captures": excluded,
            "events": events, "healthy_account_pressure": pressure_summary(healthy),
            "low_quota_account_pressure": pressure_summary(intervention),
            "frozen_system_alarms": window_summary(sessions, ("healthy", "intervention", "boundary", "recovery"))}


def new_output(path):
    seal = path.with_name(path.stem + "-seal.json")
    live.require(not path.exists() and not seal.exists(), "Choose a new study rather than replace archived evidence")
    return seal


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("calibrate", "evaluate"))
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument("--reference", type=Path, action="append", default=[])
    args = parser.parse_args()
    study = live.confined(args.study)
    if args.action == "calibrate":
        if not args.reference:
            parser.error("Supply historical development controls with --reference")
        path = study / CALIBRATION
        seal = new_output(path)
        result = calibrate(study, args.reference)
        summary = {key: result[key] for key in ("reference_windows", "baseline_threshold", "candidate_threshold",
                                               "reference_positive_windows")}
    else:
        if args.reference:
            parser.error("The evaluation uses the sealed calibration already bound to this study")
        path = study / RESULT
        seal = new_output(path)
        fit = study / CALIBRATION
        live.require(live.read(fit.with_name(fit.stem + "-seal.json"))["sha256"] == live.hashed(fit),
                     "Prospective calibration seal differs")
        result = evaluate(study, live.read(fit))
        summary = {key: result[key] for key in ("healthy_account_pressure", "low_quota_account_pressure")}
    atomic_json(path, result)
    checksum = live.hashed(path)
    atomic_json(seal, {"sha256": checksum})
    print(json.dumps({"output": str(path), "sha256": checksum, **summary}))
