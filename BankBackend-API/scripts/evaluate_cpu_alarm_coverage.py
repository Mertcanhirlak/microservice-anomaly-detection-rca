"""Compare parallel CPU and application alarm channels on sealed development runs."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.protocol import SERVICES, atomic_json
from ml_live import validation as live
from ml_models.evidence_fusion import decision, fuse_window
from ml_models.v2_detectors import combine_decisions
from scripts.evaluate_r2_confirmation import load_cpu_study
from scripts.evaluate_trace_sources import bound_run
from scripts.evaluate_window_trace_loss import load_study


WIDTH_SECONDS = 10
CHANNELS = ("r2", "application", "calibrated_pressure")
POLICIES = {name: (name,) for name in CHANNELS}
POLICIES.update({
    "r2_or_pressure": ("r2", "calibrated_pressure"),
    "application_or_pressure": ("application", "calibrated_pressure"),
})
PHASES = ("healthy", "intervention", "boundary", "recovery")
HEALTHY_REFERENCE_SCOPES = {"technical_guarded_http_source_check", "independent_application_fault_validation"}
SHARED_IDENTITIES = ("model", "application_policy", "cpu_calibration", "fusion", "deployment")


def decisions(signals):
    channels = {name: decision(signals[name]) for name in CHANNELS}
    return {policy: combine_decisions([channels[channel] for channel in members])
            for policy, members in POLICIES.items()}


def replay_evidence(rows):
    return fuse_window(ml_alarm=combine_decisions([row["ml"]["alarm"] for row in rows]),
                       application_alarm=combine_decisions([row["application"]["alarm"] for row in rows]),
                       cpu_rows=[{"service": row["service"], "alarm": row["cpu"]["alarm"],
                                  "throttled_seconds_per_second": row["cpu"]["rate"]} for row in rows],
                       expected_services=sorted(SERVICES))


def read_session(record, archived, identities, *, healthy_only=False):
    live.require(record["audit"]["passed"] and all(record[key] == archived[key] for key in
                 ("ordinal", "condition", "case", "run_path", "capture_seal_sha256")), "Session binding differs")
    seal = record["capture_seal_sha256"]
    run, manifest = bound_run({"run": record["run_path"], "seal_sha256": seal})
    config = manifest["config"]
    live.require(config["partition"] == "development_only", "Only development captures are allowed")
    origin = manifest["measurement_start_unix_ns"]
    expected = config["duration_seconds"] // WIDTH_SECONDS
    live.require(len(archived["windows"]) == expected, "Incomplete window inventory")
    target = record["case"]["target"]
    treated = record["condition"] == "treatment" and not healthy_only
    windows, diagnostics = [], []
    entries = live.lines(run / "live/responses.jsonl")
    for index, (saved, entry) in enumerate(zip(archived["windows"], entries, strict=True)):
        response = entry["response"]
        end = origin + (index + 1) * WIDTH_SECONDS * 10**9
        delivered = int(entry["delivered_unix_ns"])
        signals = response["evidence"]["signals"]
        phase = saved["phase"]
        live.require(phase in PHASES and index == saved["index"] == response["window_index"]
                     and end == saved["end_unix_ns"] == int(response["asof_unix_ns"])
                     and origin + index * WIDTH_SECONDS * 10**9 == int(response["window_start_unix_ns"])
                     and delivered == saved["delivered_unix_ns"] and delivered >= end
                     and all(signals[name] is saved["signals"][name] for name in CHANNELS)
                     and response["identities"] == identities,
                     "Archived window alignment, evidence or inference identity differs")
        if healthy_only and phase != "healthy":
            continue
        cpu_source = response["evidence"]["cpu_source_candidate"]
        replayed = replay_evidence(response["services"])
        live.require(all(replayed["signals"][name] is signals[name] for name in CHANNELS)
                     and replayed["cpu_source_candidate"] == cpu_source, "Per-service evidence differs from the archive")
        windows.append({"index": index, "phase": phase, "end_unix_ns": end, "delivered_unix_ns": delivered,
                        "signals": {name: signals[name] for name in CHANNELS}, "decisions": decisions(signals),
                        "cpu_source_candidate": cpu_source})
        if treated and phase == "intervention":
            service, = (row for row in response["services"] if row["service"] == target)
            diagnostics.append({"index": index, "directional_r2": service["ml"]["heads"]["directional_robust"],
                                "application": service["application"], "cpu": service["cpu"]})
    live.require(windows, "A session has no usable windows")
    session = {"run": run.name, "seal_sha256": seal, "pair_id": record["pair_id"], "target": target,
               "condition": record["condition"], "rate": config["workload_family"], "mix": config["workload_mix"],
               "windows": windows}
    if not healthy_only:
        session["comparison"] = {key: archived[key] for key in
                                 ("comparison_p95_ms", "comparison_requests", "comparison_errors")}
    if treated:
        observation = live.read(run / "labels/cpu-observation.json")
        case, active, late = record["case"], observation["active"], observation["late"]
        live.require(diagnostics and active["observed_unix_ns"] == archived["first_confirmed_hit_ns"]
                     and observation["quota_us"] == active["quota"] == late["quota"] == case["quota_us"]
                     and active["observed_unix_ns"] < late["observed_unix_ns"] < observation["release_started_unix_ns"],
                     "Live quota receipt or intervention window is invalid")
        stats = {key: late["stats"][key] - active["stats"][key] for key in
                 ("nr_periods", "nr_throttled", "throttled_usec")}
        live.require(all(value >= 0 for value in stats.values()), "CPU counter decreased during the intervention")
        session["intervention"] = {"nominal_quota_us": case["nominal_quota_us"], "quota_us": case["quota_us"],
                                   "active_unix_ns": active["observed_unix_ns"], "counter_delta": stats,
                                   "counter_elapsed_seconds": (late["observed_unix_ns"] - active["observed_unix_ns"]) / 10**9,
                                   "target_windows": diagnostics}
    return session


def first_alarm(windows, policy, anchor):
    hit = next((w for w in windows if w["decisions"][policy] is True), None)
    if hit is None:
        return None
    channels = [name for name in POLICIES[policy] if hit["signals"][name] is True]
    return {"index": hit["index"], "window_seconds": (hit["end_unix_ns"] - anchor) / 10**9,
            "delivery_seconds": (hit["delivered_unix_ns"] - anchor) / 10**9, "channels": channels,
            "cpu_source_candidate": hit["cpu_source_candidate"] if "calibrated_pressure" in channels else None}


def paired_events(sessions):
    pairs = {}
    for session in sessions:
        pair = pairs.setdefault(session["pair_id"], {})
        condition = session["condition"]
        live.require(condition not in pair, "Duplicate CPU pair condition")
        pair[condition] = session
    events = []
    for pair_id, pair in pairs.items():
        live.require(pair.keys() == {"control", "treatment"}, "Incomplete CPU pair")
        control, treatment = pair["control"], pair["treatment"]
        live.require(all(control[key] == treatment[key] for key in ("target", "rate", "mix"))
                     and control["comparison"]["comparison_requests"] == treatment["comparison"]["comparison_requests"],
                     "CPU treatment does not match its control")
        intervention = treatment["intervention"]
        windows = [w for w in treatment["windows"] if w["phase"] == "intervention"]
        events.append({"pair_id": pair_id, "target": treatment["target"], "mix": treatment["mix"], "rate": treatment["rate"],
                       "control_run": control["run"], "treatment_run": treatment["run"],
                       "control_comparison": control["comparison"], "treatment_comparison": treatment["comparison"],
                       "first_alarm": {name: first_alarm(windows, name, intervention["active_unix_ns"])
                                       for name in POLICIES},
                       "intervention": intervention})
    return events


def window_summary(sessions, phases):
    report = {}
    for policy in POLICIES:
        counts = {phase: Counter() for phase in phases}
        episodes = 0
        for session in sessions:
            previous_index = None
            for window in session["windows"]:
                phase = window["phase"]
                value = window["decisions"][policy]
                if phase in counts:
                    state = "unknown" if value is None else "alarm" if value else "clear"
                    counts[phase][state] += 1
                if phase == "healthy" and value is True:
                    index = window["index"]
                    episodes += previous_index is None or index != previous_index + 1
                    previous_index = index
                else:
                    previous_index = None
        healthy = counts["healthy"].total()
        report[policy] = {"phases": {phase: {"windows": values.total(), **{state: values[state] for state in
                                            ("alarm", "unknown", "clear")}} for phase, values in counts.items()},
                          "healthy_episodes": episodes,
                          "healthy_episodes_per_hour": episodes * 3600 / (healthy * WIDTH_SECONDS) if healthy else None}
    return report


def evaluate(cpu_studies, healthy_studies):
    cohorts, cpu_sessions, healthy_reference, events = {}, [], [], []
    shared_identities = None
    for cpu_only, paths in ((True, cpu_studies), (False, healthy_studies)):
        for path in paths:
            study = live.confined(path)
            live.require(study.name not in cohorts, "Duplicate development study")
            plan = live.read(study / "protocol.json")
            identities = plan["identities"]
            frozen = {name: identities[name] for name in SHARED_IDENTITIES}
            if shared_identities is None:
                shared_identities = frozen
            live.require(frozen == shared_identities, "Studies used different frozen inference policies")
            if cpu_only:
                rows = list(load_cpu_study(study))
                binding = rows[0][0]
                sessions = [read_session(record, archived, identities) for _, record, archived in rows]
                cohort_events = paired_events(sessions)
                events.extend({"study": study.name, **event} for event in cohort_events)
                cpu_sessions.extend(sessions)
            else:
                live.require(plan["scope"] in HEALTHY_REFERENCE_SCOPES and plan.get("application_faults"),
                             "Only healthy windows from development application studies are allowed")
                _, binding, records, archive = load_study(study)
                sessions = [read_session(record, archived, identities, healthy_only=True)
                            for record, archived in zip(records, archive, strict=True)]
                healthy_reference.extend(sessions)
            cohorts[study.name] = {"kind": "cpu_pairs" if cpu_only else "healthy_reference",
                                  "binding": binding, "inference_implementation_sha256": identities["implementation"],
                                  "captures": [{"run": session["run"],
                                  "seal_sha256": session["seal_sha256"]} for session in sessions]}
    all_sessions = cpu_sessions + healthy_reference
    live.require(events and len({session["run"] for session in all_sessions}) == len(all_sessions),
                 "Distinct captures and at least one matched CPU intervention are required")
    summary = {policy: {"events": len(events), "detected": sum(event["first_alarm"][policy] is not None for event in events)}
               for policy in POLICIES}
    return {"schema": "bank-cpu-alarm-coverage/1.0", "scope": "retrospective development live archives",
            "evaluator_sha256": live.hashed(__file__), "identities": shared_identities, "policies": POLICIES,
            "cohorts": cohorts, "event_summary": summary, "events": events,
            "cpu_cohort_windows": window_summary(cpu_sessions, PHASES),
            "healthy_reference_windows": window_summary(healthy_reference, ("healthy",)),
            "all_healthy_windows": window_summary(all_sessions, ("healthy",))}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu-study", type=Path, action="append", required=True)
    parser.add_argument("--healthy-study", type=Path, action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    seal = args.output.with_name(args.output.stem + "-seal.json")
    if args.output.exists() or seal.exists():
        parser.error("Choose a new output path to preserve the existing result")
    result = evaluate(args.cpu_study, args.healthy_study)
    atomic_json(args.output, result)
    checksum = live.hashed(args.output)
    atomic_json(seal, {"evaluation_sha256": checksum})
    print(json.dumps({"output": str(args.output), "sha256": checksum, "events": result["event_summary"],
                      "healthy": result["all_healthy_windows"]}))
