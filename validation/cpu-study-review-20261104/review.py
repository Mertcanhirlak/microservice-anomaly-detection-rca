"""Offline review of the completed CPU study and first-alarm RCA candidate."""

from collections import Counter, defaultdict
import json
from math import isclose, isfinite
from pathlib import Path
from statistics import median
import sys

import joblib
import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "BankBackend-API"))

from experiments.campaign_processing import verify_processed
from experiments.collection_campaign import file_hash, read, require
from experiments.matched_pilot import BUNDLE
from experiments.protocol import REPO, atomic_json
from ml_models import matched_pilot_evaluation, two_day_inputs as inputs
from ml_models import two_day_study as r2
from ml_models.cpu_study_evaluation import METHOD, SCHEMA, rank
from ml_models.evaluation import counts, injection_phase, system_decision

CPU = "20261103T135030Z-cpu-continuation-44292b0c"
FOLLOWUP = "20261103T110118Z-matched-r2-followup-1b4ed904"
P95 = "trace_latency_p95_seconds"


def jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def training_graph(services, edges):
    downstream = {s: set() for s in services}
    for edge in edges:
        if edge["dataset"] == "Bank":
            caller, callee = edge["caller"], edge["callee"]
            require(caller in downstream and callee in downstream, "Unknown graph service")
            downstream[caller].add(callee)
    for service in services:
        for reachable in downstream.values():
            if service in reachable:
                reachable.update(downstream[service])
    require(all(s not in children for s, children in downstream.items()), "Cyclic graph")
    return downstream


def ranked(group, services, downstream):
    if system_decision(group, services) is not True:
        return None
    heads = {r["service"]: r["heads"][METHOD] for r in group}
    if set(heads) != set(services) or any(h["score"] is None or h["threshold"] <= 0 for h in heads.values()):
        return None
    alarming = {r["service"] for r in group if r["alarm"] is True}
    frontier = {s for s in alarming if not downstream[s] & alarming}
    return {s: (int(s in frontier), h["score"] / h["threshold"]) for s, h in heads.items()}


def first_alarm_ranks(path, services, downstream, positive, roots):
    groups = defaultdict(list)
    for row in jsonl(path / "predictions.jsonl"):
        if row["method"] == METHOD:
            groups[(row["session_id"], row["window_index"])].append(row)
    alarms = {}
    for key, group in sorted(groups.items()):
        sid, window = key
        require(len(group) == len(services), "Unexpected prediction inventory")
        if sid in roots and key in positive and sid not in alarms and system_decision(group, services) is True:
            alarms[sid] = (window, group, ranked(group, services, downstream))
    result = []
    for sid, target in sorted(roots.items()):
        window, group, scores = alarms.get(sid, (None, None, None))
        baseline = rank(group, target, services) if group else None
        candidate = None
        if scores is not None:
            tier, value = scores[target]
            ties = sum(t == tier and isclose(v, value, abs_tol=1e-12, rel_tol=1e-12) for t, v in scores.values())
            better = sum(t > tier or (t == tier and v > value and not isclose(v, value, abs_tol=1e-12, rel_tol=1e-12))
                         for t, v in scores.values())
            candidate = {"best_rank": better + 1, "worst_rank": better + ties,
                         "unique_top1": better == 0 and ties == 1}
        result.append({"session": sid, "source": target, "first_alarm_window": window,
                       "reference": baseline, "topology": candidate})
    return result


def trace_p95(dataset):
    values = {}
    for row in pq.read_table(dataset / "features/features.parquet", filters=[("feature", "=", P95)]).to_pylist():
        if row["observed"] and row["value"] is not None:
            require(row["last_used_unix_ns"] <= row["asof_unix_ns"] and isfinite(row["value"]), "Invalid p95 observation")
            key = inputs.identity(row)
            require(key not in values, "Duplicate p95 observation")
            values[key] = row["value"]
    return values


def upper_p95(services):
    approved = set(read(BUNDLE / "registration.json")["plans"]["joint"]["approved"]["validation"])
    require(len(approved) == 24, "Validation inventory differs")
    values = defaultdict(list)
    seen = set()
    for path in (inputs.DAY1_DATA, inputs.DAY2_DATA):
        verify_processed(path)
        for key, value in trace_p95(path).items():
            sid, service, _, _ = key
            if sid in approved:
                values[service].append(value)
                seen.add(sid)
    require(seen == approved and set(values) == set(services), "Missing healthy p95 observations")
    return {s: {"threshold_seconds": max(v), "observed_windows": len(v)} for s, v in sorted(values.items())}


def p95_decision(rows, services, limits):
    decisions = {r["service"]: None if r["p95"] is None else r["p95"] > limits[r["service"]]["threshold_seconds"]
                 for r in rows}
    system = system_decision([{"service": s, "alarm": a} for s, a in decisions.items()], services)
    return system, decisions


def session_summary(windows):
    result = counts(windows)
    result["event_detected"] = result["true_positive"] > 0
    result["clean_event_detected"] = result["event_detected"] and all(
        w["alarm"] is False for w in windows if w["phase"] == "pre_injection")
    return result


def diagnostics(dataset, services, sessions, by_id):
    limits = upper_p95(services)
    models = joblib.load(BUNDLE / "models.joblib")
    p95 = trace_p95(dataset)
    diagnostics = defaultdict(list)
    for service in services:
        model = models[service, METHOD]
        for window, row in r2.numeric_rows(dataset / "features", service, by_id):
            require(window["partition"] == "development_only" and window["eligible_for_bank_scoring"], "Unexpected feature role/quality")
            key = inputs.identity(row)
            values = {name: row[name] for name in model.names}
            parts = {}
            for i, (name, value) in enumerate(values.items()):
                z = (value - model.base.center[i]) / model.base.scale[i]
                parts[name] = float(abs(z) if model.definition["directions"][name] == "absolute" else max(0, z))
            score = max(parts.values())
            diagnostics[key[0], key[2]].append({"service": service, "feature": max(parts, key=parts.get),
                "score": score, "alarm": score > model.threshold, "p95": p95.get(key)})
    report = []
    for session in sessions:
        sid = session["session"]
        target = session["case"]["target"]
        tally, features, p95_alarms, combined = Counter(), Counter(), [], []
        for window in session["windows"]:
            rows = diagnostics[sid, window["window_index"]]
            require(system_decision(rows, services) == window["alarm"], "Model feature decomposition differs")
            scope = window["phase"]
            if scope in {"healthy_control", "pre_injection"}:
                for r in rows:
                    if r["alarm"]:
                        features[r["service"] + "/" + r["feature"]] += 1
            p95_alarm, decisions = p95_decision(rows, services, limits)
            combined_alarm = True if window["alarm"] or p95_alarm is True else p95_alarm
            p95_alarms.append({"phase": scope, "alarm": p95_alarm})
            combined.append({"phase": scope, "alarm": combined_alarm})
            if scope == "injection_overlap":
                target_row = next(r for r in rows if r["service"] == target)
                tally["r2_target_alarms"] += int(target_row["alarm"])
                tally["p95_target_observed"] += int(target_row["p95"] is not None)
                tally["p95_target_alarms"] += int(decisions[target] is True)
        report.append({"ordinal": session["ordinal"], "target": target, "dose": session["case"]["dose"],
            "condition": session["condition"], "healthy_r2_service_alarm_drivers": dict(features),
            "target_exposure": dict(tally), "p95_only": session_summary(p95_alarms), "r2_or_p95": session_summary(combined)})
    return {"calibration": limits, "sessions": report}


def followup_p95(dataset, labels, services, limits):
    features = trace_p95(dataset)
    grouped = defaultdict(list)
    for row in labels:
        grouped[(row["session_id"], row["window_index"])].append(row)
    sessions = defaultdict(list)
    for (sid, _), group in sorted(grouped.items()):
        require({r["service"] for r in group} == set(services), "Followup label window differs")
        label = group[0]
        rows = [{"service": r["service"], "p95": features.get(inputs.identity(r))} for r in group]
        alarm, _ = p95_decision(rows, services, limits)
        phase = injection_phase(label, label["asof_unix_ns"] - 10_000_000_000, label["asof_unix_ns"])
        sessions[sid].append({"phase": phase, "alarm": alarm})
    return {sid: session_summary(windows) for sid, windows in sessions.items()}


def main():
    path = REPO / "experiments/studies" / CPU
    dataset = inputs.COLLECTIONS / CPU
    evaluation = r2.MODELS / (CPU + "-evaluation")
    followup = r2.MODELS / (FOLLOWUP + "-evaluation")
    processing = verify_processed(dataset)
    matched_pilot_evaluation.verify(followup)
    record = inputs.verify_files(evaluation, SCHEMA, "completed")
    model = r2.verify_bundle(BUNDLE)
    bindings = [path / "collection.json", dataset / "processing.json", BUNDLE / "manifest.json"]
    keys = ["collection_sha256", "processing_sha256", "model_manifest_sha256"]
    require(all(file_hash(p) == record[k] for p, k in zip(bindings, keys)), "CPU evaluation binding differs")
    require(read(followup / "manifest.json")["model_manifest_sha256"] == record["model_manifest_sha256"], "Followup model differs")
    state, metrics = read(bindings[0]), read(evaluation / "metrics.json")
    continuation = read(path / "study.json")["continuation"]
    parent_collection = Path(continuation["path"]) / "collection.json"
    require(file_hash(parent_collection) == continuation["collection_sha256"], "Original CPU collection changed")
    require(processing and model["mode"] == "joint" and state["status"] == "completed" and len(state["sessions"]) == 32,
            "Incomplete study")
    by_id = {"bank:" + read(Path(r["run_path"]) / "manifest.json")["run_id"]: r for r in state["sessions"]}
    require(all(r["passed"] and not r["audit"]["errors"] for r in by_id.values()), "Rejected capture")
    services = read(dataset / "features/manifest.json")["policy"]["bank_services"]
    graph = read(BUNDLE / "training-topology.json")
    downstream = training_graph(services, graph["edges"])
    positive = {(d["session"], w["window_index"]) for d in metrics["sessions"] for w in d["windows"]
                if w["phase"] == "injection_overlap"}
    roots = {sid: r["case"]["target"] for sid, r in by_id.items() if r["condition"] == "treatment"}
    cpu_ranks = first_alarm_ranks(evaluation, services, downstream, positive, roots)
    expected = {d["session"]: d for d in metrics["sessions"]}
    require(all(r["reference"] == expected[r["session"]]["first_alarm_root_rank"] for r in cpu_ranks),
            "First alarm reference differs")
    labels = jsonl(inputs.COLLECTIONS / FOLLOWUP / "features/evaluation-labels.jsonl")
    labeled = [r for r in labels if r["root_service"] and not r["healthy_control"]]
    windows = {(r["session_id"], r["window_index"]) for r in labeled
               if injection_phase(r, r["asof_unix_ns"] - 10_000_000_000, r["asof_unix_ns"]) == "injection_overlap"}
    followup_ranks = first_alarm_ranks(followup, services, downstream, windows,
                                       {r["session_id"]: r["root_service"] for r in labeled})

    pair_changes = defaultdict(list)
    for contrast in metrics["paired_request_contrasts"]:
        pair_changes[contrast["scenario"]].append(contrast["observed_differences"]["client_p95_ms"])
    p95_review = diagnostics(dataset, services, metrics["sessions"], by_id)
    p95_review["followup"] = followup_p95(inputs.COLLECTIONS / FOLLOWUP, labels, services, p95_review["calibration"])
    checks = [*bindings, parent_collection, evaluation / "manifest.json", followup / "manifest.json", Path(__file__)]
    report = {"scope": "offline development review", "inputs_sha256": {p.relative_to(REPO.parent).as_posix(): file_hash(p) for p in checks},
        "http_status": dict(sum((Counter(r["audit"]["all_http_status_counts"]) for r in by_id.values()), Counter())),
        "requests_planned": sum(r["audit"]["planned_requests"] for r in by_id.values()),
        "requests_observed": sum(r["audit"]["observed_requests"] for r in by_id.values()),
        "r2_cases": metrics["cases"], "phases": metrics["phases"],
        "client_p95_delta_ms": {k: {"median": median(v), "min": min(v), "max": max(v)} for k, v in pair_changes.items()},
        "throttling_evidence": {str(r["ordinal"]): r["audit"]["throttling_delta"] for r in by_id.values() if r["condition"] == "treatment"},
        "inherited_sessions": continuation["inherited_sessions"], "protected_history": r2.protect_history(),
        "topology_cpu": cpu_ranks, "topology_followup": followup_ranks, "p95_shadow": p95_review}
    atomic_json(HERE / "review.json", report)
    print(HERE / "review.json")


if __name__ == "__main__":
    main()
