"""Measure the alarm load of the fixed Account CPU candidate on nominal captures."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.protocol import atomic_json, load_config, percentile
from ml_live import validation as live
from scripts.evaluate_account_cpu_repeat import WIDTH, account_decisions, account_windows, counter_delta, describe
from scripts.evaluate_r2_confirmation import load_cpu_study


RESULT = "account-nominal-alarm-evaluation.json"
CPU_POLICIES = ("frozen_account_pressure", "candidate_account_pressure")
POLICIES = (*CPU_POLICIES, "application", "r2")


def alarm_runs(windows, policy):
    runs = []
    for window in windows:
        if window["decisions"][policy] is True:
            index = window["index"]
            if runs and runs[-1]["last"] + 1 == index:
                runs[-1]["last"] = index
            else:
                runs.append({"first": index, "last": index})
    return runs


def workload_summary(sessions, context=None):
    series = [[w for w in session["windows"] if context is None or w["cpu"]["context"] == context]
              for session in sessions]
    windows = [w for items in series for w in items]
    seconds = len(windows) * (WIDTH // 10**9)
    summary = {}
    for policy in POLICIES:
        counts = Counter(w["decisions"][policy] for w in windows)
        episodes = sum(len(alarm_runs(items, policy)) for items in series)
        summary[policy] = {"alarm": counts[True], "clear": counts[False], "unknown": counts[None],
                           "episodes": episodes, "episodes_per_hour": episodes * 3600 / seconds if seconds else None}
    return {"sessions": len(sessions), "windows": len(windows), "wall_seconds": seconds,
            "pressures": describe([w["cpu"]["persistent_score"] for w in windows]), "decisions": summary}


def request_windows(run, expected, rate):
    grouped = defaultdict(list)
    for row in live.lines(run / "requests.jsonl"):
        index = row["offset_ns"] // WIDTH
        if 0 <= index < expected:
            grouped[index].append(row)
    requests = [row for rows in grouped.values() for row in rows]
    live.require(len(requests) == expected * rate * (WIDTH // 10**9)
                 and all(row["outcome"] == "http" and row["http_status"] == 200 for row in requests),
                 "Nominal HTTP outcomes differ from the registered traffic")
    p95 = percentile([row["latency_ns"] / 10**6 for row in requests], .95)
    windows = {i: {"http_200": len(rows), "p95_ms": percentile([row["latency_ns"] / 10**6 for row in rows], .95)}
               for i, rows in grouped.items()}
    return {"http_200": len(requests), "p95_ms": p95}, windows


def score_nominal(study, archived, record, plan):
    run = Path(archived["run"])
    config = load_config(study / f"session-{record['ordinal']:03d}.json")
    case = record["case"]
    manifest = live.read(run / "manifest.json")
    observation = live.read(run / "labels/cpu-observation.json")
    expected = plan["acceptance"]["window_count_per_session"]
    live.require(record["condition"] == "control" and config == manifest["config"] and config["fault"] is None
                 and config["partition"] == "development_only" and config["nominal_quota_us"] == case["nominal_quota_us"]
                 and config["cpu_target"] == case["target"] == plan["shadow_policy"]["target"]
                 and observation["status"] == "completed" and observation["quota_us"] is None
                 and observation["nominal_applied"]["observed_unix_ns"] <= manifest["measurement_start_unix_ns"]
                 and observation["nominal_at_finish"]["observed_unix_ns"] >= manifest["measurement_end_unix_ns"]
                 and observation["unlimited_after"]["quota"] is None
                 and all(observation[name]["quota"] == case["nominal_quota_us"]
                         for name in ("nominal_applied", "before", "active", "late", "nominal_at_finish"))
                 and len(archived["windows"]) == expected, "Nominal quota or capture evidence differs")
    http_summary, http_windows = request_windows(run, expected, case["rate"])
    windows = []
    for row in account_windows(archived):
        live.require(row["phase"] == "healthy" and row["index"] in http_windows, "A nominal window is incomplete")
        decisions = account_decisions(row["cpu"], plan["shadow_policy"]["strictly_above"])
        decisions.update({policy: row["signals"][policy] for policy in ("application", "r2")})
        windows.append({"index": row["index"], "cpu": row["cpu"], "decisions": decisions,
                        "http": http_windows[row["index"]]})
    context = plan["shadow_policy"]["context"]
    live.require(sum(w["cpu"]["context"] == context for w in windows) == expected - 60 * 10**9 // WIDTH,
                 "Candidate context coverage differs")
    return {"ordinal": record["ordinal"], "run": run.name, "capture_seal_sha256": archived["seal_sha256"],
            "workload": case, "http": http_summary, "counters": counter_delta(archived, list(range(expected))),
            "episodes": {policy: alarm_runs(windows, policy) for policy in POLICIES}, "windows": windows}


def evaluate(study):
    study = live.confined(study)
    plan = live.read(study / "protocol.json")
    live.require(plan.get("account_cpu_nominal") is True and plan["shadow_policy"] == live.ACCOUNT_CPU_SHADOW,
                 "A registered nominal Account CPU study is required")
    rows = list(load_cpu_study(study))
    sessions = [score_nominal(study, session, record, plan) for _, record, session in rows]
    live.require(len({s["run"] for s in sessions}) == len(sessions)
                 and tuple(s["workload"] for s in sessions) == live.ACCOUNT_CPU_NOMINAL_CASES,
                 "Nominal study inventory differs")
    profiles = {}
    for key in dict.fromkeys(s["workload"]["mix"] for s in sessions):
        same_profile = [s for s in sessions if s["workload"]["mix"] == key]
        profiles[key] = {"full": workload_summary(same_profile),
                         "candidate_context": workload_summary(same_profile, plan["shadow_policy"]["context"])}
    return {"schema": "bank-account-nominal-cpu-alarms/1.0", "binding": rows[0][0], "identities": plan["identities"],
            "evaluator_sha256": live.hashed(__file__), "shadow_policy": plan["shadow_policy"],
            "continuation": plan.get("continuation"),
            "full": workload_summary(sessions), "candidate_context": workload_summary(sessions, plan["shadow_policy"]["context"]),
            "profiles": profiles, "sessions": sessions}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", required=True, type=Path)
    args = parser.parse_args()
    study = live.confined(args.study)
    path = study / RESULT
    seal = path.with_name(path.stem + "-seal.json")
    live.require(not path.exists() and not seal.exists(), "An evaluation already exists for this study")
    report = evaluate(study)
    atomic_json(path, report)
    checksum = live.hashed(path)
    atomic_json(seal, {"sha256": checksum})
    print(json.dumps({"output": str(path), "sha256": checksum, "candidate_context": report["candidate_context"]}))
