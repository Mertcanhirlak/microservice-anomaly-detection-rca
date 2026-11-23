"""Preregister the Account normal-capacity screen and summarize every attempt."""

from collections import defaultdict
import random

REFERENCE = "20261105T140638Z-healthy-quota-continuation-9a2a6a38"
LIMIT_MS = 250


def specification(base):
    account = next(c for c in base["cases"] if c["target"] == "bank-account" and c["dose"] == "strong")
    cases = [{**account, "dose": "capacity", "nominal_quota_us": quota} for quota in (None, 60000, 100000)]
    return {**base, "cases": cases, "capacity_check": True, "counter_pilot": True,
            "max_minutes": 110, "nominal_control_p95_ms": {"bank-account": LIMIT_MS}}


def design(spec, seed):
    rng = random.Random(seed)
    seeds = rng.sample(range(2**31), 10)
    cells = [(case, warmup) for case in spec["cases"] for warmup in (72, 102)
             if case["nominal_quota_us"] is not None or warmup == 102]
    rng.shuffle(cells)
    rows = []
    for block in (1, 2):
        order = cells if block == 1 else list(reversed(cells))
        for case, warmup in order:
            n = len(rows) + 1
            rows.append({"ordinal": n, "case": case, "condition": "control", "profile": "steady",
                         "warmup_seconds": warmup, "analysis_role": "capacity_screen", "collection_day": 0,
                         "pair_id": f"capacity-{n:02d}", "block": block, "repetition": block, "seed": seeds[n - 1]})
    return rows


def request_p95(requests, percentile):
    rows = list(requests)
    if not rows or any(r.get("outcome") != "http" or type(r.get("started_unix_ns")) is not int
                       or type(r.get("finished_unix_ns")) is not int
                       or r["finished_unix_ns"] < r["started_unix_ns"] for r in rows):
        return None
    return percentile([(r["finished_unix_ns"] - r["started_unix_ns"]) / 1e6 for r in rows], .95)


def latency_review(requests, percentile):
    sections = {
        "last_30s_warmup_p95_ms": request_p95((r for r in requests if -30e9 <= r["offset_ns"] < 0), percentile),
        "first_30s_measurement_p95_ms": request_p95((r for r in requests if 0 <= r["offset_ns"] < 30e9), percentile),
        "later_measurement_p95_ms": request_p95((r for r in requests if r["offset_ns"] >= 30e9), percentile),
        "p95_ms": request_p95((r for r in requests if r["offset_ns"] >= 0), percentile),
    }
    return {**sections, "limit_ms": LIMIT_MS,
            "within_review_limit": all(v is not None and v <= LIMIT_MS for v in sections.values())}


def summarize(sessions):
    cells = defaultdict(list)
    for row in sessions:
        key = row["case"]["nominal_quota_us"], row["warmup_seconds"]
        cells[key].append(row)
    reviews = []
    for (quota, warmup), rows in cells.items():
        good = len(rows) == 2 and all(r["passed"] and r["audit"]["control_latency"]["within_review_limit"] for r in rows)
        reviews.append({"normal_quota_us": quota, "warmup_seconds": warmup, "ordinals": [r["ordinal"] for r in rows],
                        "both_repetitions_pass": good, "latency": [r["audit"]["control_latency"] for r in rows],
                        "http_status_counts": [r["audit"]["all_http_status_counts"] for r in rows]})
    reference = next((r for r in reviews if r["normal_quota_us"] is None), None)
    reference_ok = reference is not None and reference["both_repetitions_pass"]
    candidates = [r for r in reviews if r["normal_quota_us"] is not None and r["both_repetitions_pass"]]
    chosen = min(candidates, key=lambda r: (r["normal_quota_us"], r["warmup_seconds"])) if reference_ok and candidates else None
    return {"purpose": "normal-capacity development screen", "planned_attempts": 10, "recorded_attempts": len(sessions),
            "unlimited_reference_pass": reference_ok,
            "status": "candidate_found" if chosen else "no_qualifying_baseline",
            "candidate": {"normal_quota_us": chosen["normal_quota_us"], "warmup_seconds": chosen["warmup_seconds"]} if chosen else None,
            "cells": reviews}


def matched_specification(base, candidate):
    quota, warmup = candidate["normal_quota_us"], candidate["warmup_seconds"]
    cases = [{**c, "nominal_quota_us": quota} for c in base["cases"] if c["target"] == "bank-account"]
    if len(cases) != 2 or quota not in (60000, 100000) or warmup not in (72, 102):
        raise ValueError("The matched study needs an accepted capacity-screen candidate")
    if any(c["quota_us"] >= quota for c in cases):
        raise ValueError("The fault quota must be below the normal baseline")
    return {**base, "cases": cases, "stable_faults": True, "counter_pilot": True, "observe_host": True,
            "warmup_seconds": warmup, "repetitions_per_case": 2, "max_minutes": 100,
            "nominal_control_p95_ms": {"bank-account": LIMIT_MS}}


def choose_baseline(report, warmup_seconds=None):
    if report["status"] != "candidate_found" or not report["unlimited_reference_pass"]:
        raise ValueError("A verified normal-capacity baseline is required")
    candidate = dict(report["candidate"])
    if warmup_seconds is None:
        return candidate
    if warmup_seconds not in (72, 102):
        raise ValueError("Only a measured warmup duration can be selected")
    if not any(c["normal_quota_us"] == candidate["normal_quota_us"] and c["warmup_seconds"] == warmup_seconds
               and c["both_repetitions_pass"] for c in report["cells"]):
        raise ValueError("The selected warmup did not pass both capacity repetitions")
    return {**candidate, "warmup_seconds": warmup_seconds}


def dose_specification(base, candidate):
    spec = matched_specification(base, candidate)
    account = spec["cases"][0]
    cases = [{**account, "dose": name, "quota_us": quota} for name, quota in (("dose-024", 24000), ("dose-020", 20000))]
    return {**spec, "cases": cases, "dose_check": True, "repetitions_per_case": 1, "max_minutes": 50}


def dose_report(metrics, sessions):
    comparisons = []
    by_pair = defaultdict(list)
    for session in sessions:
        by_pair[session["pair_id"]].append(session)
    for contrast in metrics["paired_request_contrasts"]:
        pair = contrast["comparison_group"].split(":")[-1]
        rows = by_pair[pair]
        if len(rows) != 2 or not all(r["passed"] for r in rows):
            raise ValueError("Dose selection requires two accepted members in every pair")
        control = contrast["measurements"]["control"]
        treatment = contrast["measurements"]["treatment"]
        p95, healthy_p95 = treatment["client_p95_ms"], control["client_p95_ms"]
        latency_impact = p95 >= LIMIT_MS and p95 >= 2 * healthy_p95
        error_impact = treatment["http_error_fraction"] >= .01
        comparisons.append({"pair_id": pair, "quota_us": rows[0]["case"]["quota_us"],
                            "control": control, "treatment": treatment,
                            "observable_impact": latency_impact or error_impact})
    if len(comparisons) != 2 or len(sessions) != 4:
        raise ValueError("The dose screen needs both planned pairs")
    candidates = [r for r in comparisons if r["observable_impact"]]
    chosen = max(candidates, key=lambda r: r["quota_us"]) if candidates else None
    return {"scope": "development dose screen", "status": "dose_found" if chosen else "no_qualified_dose",
            "selected_quota_us": chosen["quota_us"] if chosen else None,
            "criterion": "Scheduled intervention p95 >=250 ms and >=2x matched control, or HTTP error fraction >=1%",
            "selection_uses_model_predictions": False, "comparisons": comparisons}


def confirmation_specification(base, candidate, quota, excluded_seeds):
    spec = matched_specification(base, candidate)
    if quota not in (20000, 24000) or quota >= candidate["normal_quota_us"]:
        raise ValueError("Only a qualified pilot dose can be confirmed")
    account = spec["cases"][0]
    return {**spec, "cases": [{**account, "dose": "confirmed", "quota_us": quota}],
            "dose_confirmation": True, "repetitions_per_case": 4, "max_minutes": 100,
            "excluded_workload_seeds": sorted(set(excluded_seeds))}


def baseline_review(requests, percentile):
    sections = {
        "last_30s_warmup_p95_ms": [r for r in requests if -30e9 <= r["offset_ns"] < 0],
        "first_30s_measurement_p95_ms": [r for r in requests if 0 <= r["offset_ns"] < 30e9],
        "next_30s_measurement_p95_ms": [r for r in requests if 30e9 <= r["offset_ns"] < 60e9],
    }
    values = {name: request_p95(rows, percentile) for name, rows in sections.items()}
    return {**values, "limit_ms": LIMIT_MS,
            "passed": all(v is not None and v <= LIMIT_MS for v in values.values())}
