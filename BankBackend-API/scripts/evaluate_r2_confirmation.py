"""Compare explicit r2 confirmation rules on sealed development live captures."""

import argparse
from collections import Counter
import json
from math import isclose
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.protocol import atomic_json
from ml_api.inference import FrozenInference, system
from ml_live import independent_http, validation as live
from scripts.evaluate_live_validation import score_session as score_cpu_session
from scripts.evaluate_trace_sources import bound_run
from scripts.evaluate_window_trace_loss import load_study


METHOD = "directional_robust"
POLICIES = ("raw_r2", "same_service_application", "current_feature_or_service_confirmation")
PHASES = ("healthy", "intervention", "boundary", "recovery")
INPUT = "live/requests.jsonl"
RESPONSE = "live/responses.jsonl"


def service_choices(raw, current, application, pressure):
    """A confirmation rule can withhold a raw alert or abstain on missing evidence."""
    if raw is not True:
        return dict.fromkeys(POLICIES, raw)
    return {"raw_r2": True, "same_service_application": application,
            "current_feature_or_service_confirmation": system([current, application, pressure])}


def exceedances(model, values, archived):
    if archived["alarm"] is None:
        live.require(archived["score"] is None, "Undecided r2 head has a score")
        return []
    contributions = {}
    for index, feature in enumerate(model.names):
        deviation = (values[feature] - model.base.center[index]) / model.base.scale[index]
        direction = model.definition["directions"][feature]
        live.require(direction in {"absolute", "positive_part"}, "Unknown directional rule")
        contributions[feature] = abs(deviation) if direction == "absolute" else max(0, deviation)
    threshold = model.threshold
    live.require(threshold == archived["threshold"] and isclose(max(contributions.values()), archived["score"],
                 rel_tol=1e-10, abs_tol=1e-12), "Frozen r2 score differs from archive")
    exceeded = [feature for feature, score in contributions.items() if score > threshold]
    live.require(bool(exceeded) is archived["alarm"], "Frozen r2 decision differs from archive")
    return exceeded


def window_decisions(payload, response, model):
    features = {row["service"]: row["features"] for row in payload["services"]}
    decisions, triggers = {}, {}
    for row in response["services"]:
        name = row["service"]
        head = row["ml"]["heads"][METHOD]
        exceeded = exceedances(model.models[name], features.get(name, {}), head)
        current = any(not feature.startswith("history_") for feature in exceeded)
        decisions[name] = service_choices(head["alarm"], current, row["application"]["alarm"], row["cpu"]["alarm"])
        if exceeded:
            triggers[name] = exceeded
    summary = {policy: system([row[policy] for row in decisions.values()]) for policy in POLICIES}
    live.require(summary["raw_r2"] is response["evidence"]["signals"]["r2"], "Reconstructed system decision differs")
    return {"decisions": summary, "services": decisions, "features_over_threshold": triggers}


def compare_session(record, session, model):
    live.require(record["audit"]["passed"] and all(record[key] == session[key] for key in
                 ("ordinal", "condition", "case", "run_path", "capture_seal_sha256")), "Capture binding differs")
    run, manifest = bound_run({"run": record["run_path"], "seal_sha256": record["capture_seal_sha256"]})
    config = manifest["config"]
    live.require(config["partition"] == "development_only", "A development-only capture is required")
    checksums = live.read(run / "checksums.json")
    live.require(all(live.hashed(run / name) == checksums[name] for name in (INPUT, RESPONSE)), "Window archive hashes differ")
    windows = []
    for sent, received, archived in zip(live.lines(run / INPUT), live.lines(run / RESPONSE), session["windows"], strict=True):
        payload, response = sent["payload"], received["response"]
        index = archived["index"]
        live.require(payload["window_index"] == response["window_index"] == index
                     and int(response["asof_unix_ns"]) == archived["end_unix_ns"]
                     and int(received["delivered_unix_ns"]) == archived["delivered_unix_ns"], "Window alignment differs")
        live.require(all(response["identities"].get(key) == value for key, value in model.identities.items()
                         if key in ("model", "application_policy", "cpu_calibration", "fusion")), "Frozen scoring identity differs")
        classified = window_decisions(payload, response, model)
        live.require(classified["decisions"]["raw_r2"] is archived["signals"]["r2"], "Reconstructed raw r2 differs")
        windows.append({"index": index, "phase": archived["phase"], **classified,
                        "delivered_unix_ns": int(received["delivered_unix_ns"])})
    return {"ordinal": record["ordinal"], "run": run.name, "target": record["case"]["target"],
            "fault_kind": record["case"].get("kind", "cpu_quota"),
            "mix": config["workload_mix"], "rate": config["workload_family"], "condition": record["condition"],
            "first_confirmed_hit_ns": session.get("first_confirmed_hit_ns", (session.get("receipt_hit_range_unix_ns") or [None])[0]),
            "windows": windows}


def summarize(sessions):
    phases = {phase: [w for s in sessions for w in s["windows"] if w["phase"] == phase] for phase in PHASES}
    reports = {}
    for policy in POLICIES:
        counts = {phase: {"windows": len(windows), "alarm": sum(w["decisions"][policy] is True for w in windows),
                          "unknown": sum(w["decisions"][policy] is None for w in windows)} for phase, windows in phases.items()}
        episodes, outcomes = 0, []
        for session in sessions:
            alarm_open = False
            for window in session["windows"]:
                active = window["phase"] == "healthy" and window["decisions"][policy] is True
                episodes += active and not alarm_open
                alarm_open = active
            if session["condition"] != "treatment":
                continue
            intervention = [w for w in session["windows"] if w["phase"] == "intervention"]
            first = next((w for w in intervention if w["decisions"][policy] is True), None)
            anchor = next((w for w in intervention if w["decisions"]["raw_r2"] is True), None)
            outcomes.append({"run": session["run"], "target": session["target"],
                             "first_alarm": first["index"] if first else None,
                             "unknown": bool(intervention) and all(w["decisions"][policy] is None for w in intervention),
                             "delay_vs_raw_windows": first["index"] - anchor["index"] if first and anchor else None,
                             "delivery_seconds": ((first["delivered_unix_ns"] - session["first_confirmed_hit_ns"]) / 1e9
                                                  if first and session["first_confirmed_hit_ns"] is not None else None),
                             "missed_raw_event": bool(anchor and not first)})
        healthy = counts["healthy"]["windows"]
        reports[policy] = {"phases": counts, "healthy_episodes": episodes,
                           "healthy_episodes_per_hour": episodes * 360 / healthy if healthy else None,
                           "events": len(outcomes), "detected": sum(x["first_alarm"] is not None for x in outcomes),
                           "missed_raw_events": sum(x["missed_raw_event"] for x in outcomes),
                           "delayed_raw_events": sum((x["delay_vs_raw_windows"] or 0) > 0 for x in outcomes),
                           "outcomes": outcomes}
    return reports


def load_cpu_study(study):
    plan, state, review = (live.read(study / name) for name in ("protocol.json", "state.json", "review.json"))
    binding = {name + "_sha256": live.hashed(study / (name + ".json")) for name in ("protocol", "state", "review")}
    state_seal = live.read(study / "state-seal.json")
    live.require(plan["scope"] == "engineering_development_pilot" and not plan.get("application_faults")
                 and state["status"] == "completed" and review["passed"]
                 and 0 < len(state["sessions"]) == len(plan["rows"]) == len(review["sessions"]), "A sealed CPU study is required")
    live.require(all(state_seal[name] == review[name] == binding[name] for name in ("protocol_sha256", "state_sha256"))
                 and live.read(study / "protocol-seal.json")["protocol_sha256"] == binding["protocol_sha256"]
                 and live.read(study / "review-seal.json")["review_sha256"] == binding["review_sha256"], "CPU study seals differ")
    for registered, record in zip(plan["rows"], state["sessions"], strict=True):
        run = Path(record["run_path"])
        archived = score_cpu_session(study, registered, record, plan["identities"])
        observation = live.read(run / "labels/cpu-observation.json") if record["condition"] == "treatment" else None
        for key in ("case", "run_path", "capture_seal_sha256"):
            archived[key] = record[key]
        archived["first_confirmed_hit_ns"] = observation["active"]["observed_unix_ns"] if observation else None
        yield binding, record, archived


def evaluate(studies, cpu_studies=()):
    model = FrozenInference()
    cohorts, all_sessions = {}, []
    for path in studies:
        study = live.confined(path)
        live.require(live.read(study / "protocol.json")["scope"] != independent_http.SCOPE,
                     "The independent test study is outside this development diagnostic")
        name, binding, state, archived = load_study(study)
        live.require(name not in cohorts, "Duplicate development study")
        live.require(all(s["case"]["kind"] in ("error", "delay") for s in archived), "Unsupported application fault type")
        sessions = [compare_session(record, session, model) for record, session in zip(state, archived, strict=True)]
        live.require(sessions and {s["condition"] for s in sessions} == {"control", "treatment"},
                     "Both conditions of an application fault cohort are required")
        cohorts[name] = {"binding": binding, "summary": summarize(sessions), "sessions": sessions}
        all_sessions.extend(sessions)
    for path in cpu_studies:
        study = live.confined(path)
        live.require(study.name not in cohorts, "Duplicate development study")
        rows = list(load_cpu_study(study))
        sessions = [compare_session(record, archived, model) for _, record, archived in rows]
        cohorts[study.name] = {"binding": rows[0][0], "summary": summarize(sessions), "sessions": sessions}
        all_sessions.extend(sessions)
    live.require(all_sessions and len({s["run"] for s in all_sessions}) == len(all_sessions),
                 "Development archives must contain distinct captures")
    by_fault_kind = {kind: summarize([s for s in all_sessions if s["fault_kind"] == kind])
                     for kind in sorted({s["fault_kind"] for s in all_sessions})}
    dependencies = ("ml_api/inference.py", "ml_models/v2_detectors.py", "scripts/evaluate_live_validation.py",
                    "scripts/evaluate_window_trace_loss.py")
    return {"schema": "bank-r2-confirmation-diagnostic/1.0", "scope": "retrospective development live archives",
            "implementation_sha256": live.hashed(Path(__file__)), "identities": model.identities,
            "dependency_sha256": {name: live.hashed(live.REPO / name) for name in dependencies},
            "policies": list(POLICIES), "cohorts": cohorts, "by_fault_kind": by_fault_kind, "summary": summarize(all_sessions)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, action="append", default=[])
    parser.add_argument("--cpu-study", type=Path, action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not (args.study or args.cpu_study):
        parser.error("Supply at least one development study")
    seal = args.output.with_name(args.output.stem + "-seal.json")
    if args.output.exists() or seal.exists():
        parser.error("Choose a new output path to preserve the existing result")
    result = evaluate(args.study, args.cpu_study)
    atomic_json(args.output, result)
    atomic_json(seal, {"evaluation_sha256": live.hashed(args.output)})
    print(json.dumps({"output": str(args.output), "sha256": live.hashed(args.output),
                      "summary": {policy: {k: v for k, v in values.items() if k != "outcomes"}
                                  for policy, values in result["summary"].items()}}))
