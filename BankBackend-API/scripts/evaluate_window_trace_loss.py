"""Replay matched Transfer call loss at the first full archived application alarm."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import platform
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.protocol import REPO, atomic_json
from ml_live import validation as live
from ml_live.http_source import guarded_http_evidence, POLICY_VERSION
from scripts import evaluate_http_error_sources as chain
from scripts import evaluate_trace_sources as latency
from scripts.evaluate_live_application_faults import existing_evaluation
from scripts import window_trace_loss as loss


TARGETS = {"bank-account", "bank-risk"}
DECLARED_METHODS = ("p95_elapsed", "http_5xx_rate", "http_chain")
DIAGNOSTIC = "guarded_http_chain"


def load_reference():
    source = latency.DATA / "trace-source-evaluation.json"
    sealed = live.read(source.with_name(source.stem + "-seal.json"))["evaluation_sha256"]
    reference = live.read(source)
    live.require(live.hashed(source) == sealed
                 and reference["implementation_sha256"] == live.hashed(latency.__file__)
                 and reference["feature_policy_sha256"] == live.hashed(latency.POLICY),
                 "The archived p95 reference or its implementation changed")
    loads = {tuple(group["workload"]): {(row["service"], row["operation"]): row["p95_ns"] for row in group["routes"]}
             for group in reference["reference"]}
    return loads, live.read(latency.POLICY)["bank_server_scope"], sealed


def outcomes(spans, start, end, scope, reference):
    samples, edges = latency.window_evidence(spans, start, end, scope)
    ranking, _ = latency.ranks(samples, edges, reference, {})
    return {"p95_elapsed": ranking["elapsed"], "http_5xx_rate": loss.http_5xx_rate(spans, start, end, scope),
            "http_chain": chain.window_evidence(spans, start, end, scope),
            DIAGNOSTIC: guarded_http_evidence(spans, start, end, scope)}


def masked_view(spans, calls, start, end, scope, reference, gateway_5xx):
    dropped = loss.dropped_spans(calls)
    live.require(len(dropped) == 2 * len(calls) and dropped <= spans.keys(), "Invalid mask span count")
    dropped_traces = {key[0] for key in dropped}
    view = {key: span for key, span in spans.items() if key not in dropped}
    return {"pairs": len(calls), "removed_spans": len(dropped),
            "target_quotas": dict(Counter(call.target for call in calls)),
            "affected_traces": len(dropped_traces), "affected_gateway_5xx": len(dropped_traces & gateway_5xx),
            "removed_calls": [{"client": call.client, "server": call.server, "target": call.target} for call in calls],
            "methods": outcomes(view, start, end, scope, reference)}


def assess_window(spans, start, end, scope, reference, archived):
    full = outcomes(spans, start, end, scope, reference)
    live.require(full["p95_elapsed"] == archived["ranking"]["elapsed"], "Complete p95 ranking differs from the sealed evaluation")
    calls = loss.matching_calls(spans, start, end, scope)
    status, size, pairs = loss.paired_masks(calls)
    roots = {key[0] for key, span in loss.server_spans(spans, start, end, scope)
             if span["service"] == chain.GATEWAY and 500 <= chain.http_status(span) < 600}
    masks, distinct = [], defaultdict(set)
    for seed, offset, contiguous, random in pairs:
        a = masked_view(spans, contiguous, start, end, scope, reference, roots)
        b = masked_view(spans, random, start, end, scope, reference, roots)
        live.require(a["target_quotas"] == b["target_quotas"], "Paired masks have different target quotas")
        left, right = loss.dropped_spans(contiguous), loss.dropped_spans(random)
        distinct["contiguous"].add(frozenset(left))
        distinct["random"].add(frozenset(right))
        a["block_start_index"] = offset
        a["block_duration_ns"] = str(max(call.end_ns for call in contiguous) - contiguous[0].start_ns)
        masks.append({"seed": seed, "identical": left == right, "contiguous": a, "random": b})
    return {"window_index": archived["index"], "start_unix_ns": str(start), "end_unix_ns": str(end),
            "eligible_pairs": len(calls), "eligible_by_target": dict(Counter(call.target for call in calls)),
            "pairs_per_mask": size, "gateway_5xx_traces": len(roots), "mask_status": status,
            "distinct_masks": {name: len(values) for name, values in distinct.items()},
            "complete": full, "paired_masks": masks}


def load_study(path):
    study = live.confined(path)
    binding = {name + "_sha256": live.hashed(study / (name + ".json")) for name in ("protocol", "state", "review")}
    state, review = (live.read(study / name) for name in ("state.json", "review.json"))
    state_seal, review_seal = (live.read(study / name) for name in ("state-seal.json", "review-seal.json"))
    live.require(state["status"] == "completed" and review["passed"]
                 and all(state_seal[name] == review[name] == binding[name] for name in ("protocol_sha256", "state_sha256"))
                 and review_seal["review_sha256"] == binding["review_sha256"], "Incomplete or unsealed study")
    source = study / "application-fault-evaluation.json"
    original = existing_evaluation(source, binding)
    live.require(original is not None, "The sealed application evaluation is required")
    return study.name, {**binding, "application_evaluation_sha256": live.hashed(source)}, state["sessions"], original["sessions"]


def assess_session(study, run_record, session, reference_by_workload, scope):
    identity = {"run": session["run_path"], "seal_sha256": session["capture_seal_sha256"]}
    live.require((run_record["ordinal"], run_record["run_path"], run_record["capture_seal_sha256"])
                 == (session["ordinal"], identity["run"], identity["seal_sha256"]) and run_record["audit"]["passed"],
                 "Session and capture binding differs")
    run, manifest = latency.bound_run(identity)
    origin = manifest["measurement_start_unix_ns"]
    reference = reference_by_workload[latency.workload(manifest["config"])]
    selected = None
    healthy, positive = 0, 0
    archived = session["windows"]
    for index, (entry, spans, window) in enumerate(zip(live.lines(run / "live/responses.jsonl"),
             latency.closed_spans(run, origin, len(archived)), archived, strict=True)):
        start = origin + index * latency.WIDTH
        end = start + latency.WIDTH
        response = entry["response"]
        alarm = response["evidence"]["signals"]["application"]
        live.require(index == window["index"] == response["window_index"] and int(response["asof_unix_ns"]) == end
                     and alarm is window["signals"]["application"], "Sealed window or alarm differs")
        if window["phase"] == "healthy":
            healthy += 1
            positive += loss.http_5xx_rate(spans, start, end, scope)["candidate"] is not None
        if selected is None and window["phase"] == "intervention" and alarm is True:
            selected = assess_window(spans, start, end, scope, reference, window)
    base = {"study": study, "run": run.name, "target": session["case"]["target"], "condition": session["condition"],
            "rate": session["case"]["rate"], "mix": session["case"]["mix"], "capture_seal_sha256": identity["seal_sha256"],
            "healthy_windows": healthy, "healthy_5xx_candidates": positive}
    if session["condition"] == "control":
        return base
    return {**base, **(selected or {"window_index": None, "mask_status": "no_full_application_alarm", "paired_masks": []})}


def evaluate(paths):
    references, scope, reference_sha = load_reference()
    studies, controls, events = {}, [], []
    for path in paths:
        study, binding, state, archived = load_study(path)
        live.require(study not in studies, "Duplicate study")
        studies[study] = binding
        for live_record, session in zip(state, archived, strict=True):
            if session["case"]["target"] in TARGETS and session["case"]["kind"] == "error":
                result = assess_session(study, live_record, session, references, scope)
                (controls if session["condition"] == "control" else events).append(result)
    live.require(events and controls, "A matched Account or Risk HTTP error cohort is required")
    summary = summarize(events, controls)
    sources = [Path(__file__), Path(loss.__file__), Path(latency.__file__), Path(chain.__file__), latency.POLICY,
               REPO / "ml_live/http_source.py"]
    return {"schema": "bank-window-trace-loss/1.0", "scope": "archived development pilot",
            "python": platform.python_version(), "parameters": {"mask_fraction": 0.2, "seeds": loss.MASK_SEEDS,
                "min_known_http": loss.MIN_HTTP_OBSERVATIONS, "window_seconds": latency.WIDTH / 1e9,
                "guarded_chain_policy": POLICY_VERSION, "targets": sorted(TARGETS)},
            "sources_sha256": {file.relative_to(REPO).as_posix(): live.hashed(file) for file in sources},
            "p95_reference_sha256": reference_sha, "studies": studies, "summary": summary, "controls": controls, "events": events}


def summarize(events, controls):
    counts = {mode: {method: Counter() for method in (*DECLARED_METHODS, DIAGNOSTIC)}
              for mode in ("complete", "contiguous", "random")}
    for event in events:
        target = event["target"]
        modes = {"complete": [event.get("complete", {})],
                 **{mode: [pair[mode]["methods"] for pair in event["paired_masks"]] for mode in ("contiguous", "random")}}
        for mode, views in modes.items():
            for methods in views:
                for method, counter in counts[mode].items():
                    candidate = methods.get(method, {}).get("candidate")
                    counter["abstained" if candidate is None else "correct" if candidate == target else "wrong"] += 1
    return {"events": len(events), "no_full_alarm": sum(r["window_index"] is None for r in events),
            "mask_status": dict(Counter(r["mask_status"] for r in events)),
            "mask_pairs": sum(len(r["paired_masks"]) for r in events),
            "identical_mask_pairs": sum(pair["identical"] for r in events for pair in r["paired_masks"]),
            "healthy_windows": sum(r["healthy_windows"] for r in [*controls, *events]),
            "healthy_5xx_candidates": sum(r["healthy_5xx_candidates"] for r in [*controls, *events]),
            "outcomes": {mode: {method: {k: count[k] for k in ("correct", "wrong", "abstained")}
                         for method, count in by_method.items()} for mode, by_method in counts.items()}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    seal = args.output.with_name(args.output.stem + "-seal.json")
    if args.output.exists() or seal.exists():
        parser.error("Choose a fresh output and seal path")
    document = evaluate(args.study)
    atomic_json(args.output, document)
    atomic_json(seal, {"evaluation_sha256": live.hashed(args.output)})
    print(json.dumps(document["summary"], indent=2))
