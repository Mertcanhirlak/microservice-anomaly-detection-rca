"""Diagnose explicitly bounded partial HTTP-source evidence on development archives."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.protocol import atomic_json
from ml_live import independent_http, validation as live
from ml_live.http_source import TRANSFER_RESPONSE_STAGE, guarded_http_evidence
from scripts import evaluate_trace_sources as trace, window_trace_loss as loss
from scripts.evaluate_http_error_sources import GATEWAY, MIN_TRACES, http_status, trace_origin
from scripts.evaluate_window_trace_loss import load_study


MIN_SUPPORT_NUMERATOR = 4
MIN_SUPPORT_DENOMINATOR = 5
PARTIAL_TARGETS = {"bank-account", "bank-risk"}
TRANSFER = "bank-transfer"
UNPROVEN_HANDLER = "unproven_transfer_handler"
MASKS = ("complete", "contiguous", "random")


def trace_evidence(nodes, roots, scope):
    if len(roots) != 1:
        return None, "ambiguous_gateway_root"
    root = roots[0]
    if http_status(nodes[root]) != 503:
        return None, "non_503_gateway_error"
    candidate, reason = trace_origin(nodes, root, scope)
    if candidate != TRANSFER:
        return candidate, reason
    stages = [span.get(TRANSFER_RESPONSE_STAGE) for span in nodes.values()
              if span["service"] == TRANSFER and span["kind"] == 2
              and span["scope_name"] == scope and http_status(span) == 503]
    if stages == ["before_handler"]:
        return TRANSFER, "confirmed"
    if stages == ["handler"]:
        return None, UNPROVEN_HANDLER
    return None, "transfer_stage_missing_or_ambiguous"


def partial_candidate(support, reasons, total):
    if len(support) != 1 or sum(reasons.values()) != total:
        return None
    target, count = next(iter(support.items()))
    if (target in PARTIAL_TARGETS and count >= MIN_TRACES and count == reasons["confirmed"]
            and 0 < reasons[UNPROVEN_HANDLER] == total - count
            and count * MIN_SUPPORT_DENOMINATOR >= total * MIN_SUPPORT_NUMERATOR):
        return target
    return None


def compare_window(spans, start, end, scope):
    baseline = guarded_http_evidence(spans, start, end, scope)
    best = baseline["candidate"]
    result = {"guarded": best, "guarded_status": baseline["status"], "partial": best,
              "partial_status": "confirmed" if best else "abstained", "gateway_5xx_traces": baseline["gateway_5xx_traces"]}
    # The candidate adds a lower-confidence state only. The sealed rule still supplies confirmed outcomes.
    if best or not baseline["gateway_5xx_traces"]:
        return result

    roots, traces = defaultdict(list), defaultdict(dict)
    for (trace_id, span_id), span in loss.server_spans(spans, start, end, scope):
        if span["service"] == GATEWAY and 500 <= http_status(span) < 600:
            roots[trace_id].append(span_id)
    for (trace_id, span_id), span in spans.items():
        if trace_id in roots:
            traces[trace_id][span_id] = span
    support, reasons = Counter(), Counter()
    for trace_id, gateway_ids in roots.items():
        target, reason = trace_evidence(traces[trace_id], gateway_ids, scope)
        reasons[reason] += 1
        if target:
            support[target] += 1
    candidate = partial_candidate(support, reasons, len(roots))
    return {**result, "partial": candidate, "partial_status": "partial_consistent_support" if candidate else "abstained",
            "linked_support": dict(support), "trace_outcomes": dict(reasons)}


def assess_session(record, session, scope):
    live.require(record["audit"]["passed"] and all(record[key] == session[key] for key in
                 ("ordinal", "case", "condition", "run_path", "capture_seal_sha256")), "Session binding differs")
    run, manifest = trace.bound_run({"run": record["run_path"], "seal_sha256": record["capture_seal_sha256"]})
    live.require(manifest["config"]["partition"] == "development_only", "Use only development captures")
    origin = manifest["measurement_start_unix_ns"]
    row = {"run": run.name, "target": record["case"]["target"], "mix": manifest["config"]["workload_mix"],
           "condition": record["condition"], "seal_sha256": record["capture_seal_sha256"],
           "healthy_windows": 0, "healthy_candidates": Counter(), "selected": None}
    for index, (spans, window) in enumerate(zip(trace.closed_spans(run, origin, len(session["windows"])),
                                                session["windows"], strict=True)):
        start, end = origin + index * trace.WIDTH, origin + (index + 1) * trace.WIDTH
        live.require(window["index"] == index and window["end_unix_ns"] == end, "Window binding differs")
        if window["phase"] == "healthy":
            result = compare_window(spans, start, end, scope)
            row["healthy_windows"] += 1
            row["healthy_candidates"].update(key for key in ("guarded", "partial") if result[key])
        if row["selected"] is None and window["phase"] == "intervention" and window["signals"]["application"] is True:
            status, size, masks = loss.paired_masks(loss.matching_calls(spans, start, end, scope))
            views = []
            for seed, _, contiguous, random in masks:
                matched = {"contiguous": contiguous, "random": random}
                live.require(len(contiguous) == len(random) == size and Counter(c.target for c in contiguous)
                             == Counter(c.target for c in random), "Mask count or service quotas differ")
                pair = {"seed": seed}
                for name, calls in matched.items():
                    dropped = loss.dropped_spans(calls)
                    view = {key: span for key, span in spans.items() if key not in dropped}
                    pair[name] = compare_window(view, start, end, scope)
                views.append(pair)
            row["selected"] = {"index": index, "mask_status": status, "call_pairs_removed": size, "pairs": views,
                               "complete": compare_window(spans, start, end, scope)}
    return row


def summarize(sessions):
    treatments = [row for row in sessions if row["condition"] == "treatment"]
    counts = {mode: {key: Counter() for key in ("guarded", "partial")} for mode in MASKS}
    status = Counter()
    for row in treatments:
        selected = row["selected"]
        status[selected["mask_status"] if selected else "no_full_alarm"] += 1
        views = {"complete": [selected["complete"] if selected else {}]}
        for mode in MASKS[1:]:
            views[mode] = [pair[mode] for pair in selected["pairs"]] if selected else []
        for mode, results in views.items():
            for result in results:
                for key, counter in counts[mode].items():
                    candidate = result.get(key)
                    counter["correct" if candidate == row["target"] else "wrong" if candidate else "abstained"] += 1
    return {"events": len(treatments), "mask_status": dict(status), "healthy_windows": sum(x["healthy_windows"] for x in sessions),
            "healthy_candidates": dict(sum((x["healthy_candidates"] for x in sessions), Counter())),
            "outcomes": {mode: {key: {outcome: count[outcome] for outcome in ("correct", "wrong", "abstained")}
                                for key, count in methods.items()} for mode, methods in counts.items()}}


def evaluate(studies):
    scope = live.read(trace.POLICY)["bank_server_scope"]
    groups, results = {}, []
    for path in studies:
        path = live.confined(path)
        live.require(live.read(path / "protocol.json")["scope"] != independent_http.SCOPE, "Use only development studies")
        name, binding, records, sessions = load_study(path)
        live.require(name not in groups, "Duplicate development study")
        selected = [assess_session(record, session, scope) for record, session in zip(records, sessions, strict=True)
                    if session["case"]["kind"] == "error"]
        live.require(selected, "An HTTP 503 development cohort is required")
        groups[name] = {"binding": binding, "summary": summarize(selected)}
        results.extend(selected)
    live.require(results and len({s["run"] for s in results}) == len(results), "Development archives must contain distinct captures")
    dependencies = ("ml_live/http_source.py", "scripts/evaluate_http_error_sources.py", "scripts/evaluate_trace_sources.py",
                    "scripts/evaluate_window_trace_loss.py", "scripts/window_trace_loss.py")
    return {"schema": "bank-partial-http-source-diagnostic/1.0", "scope": "retrospective development archives",
            "implementation_sha256": live.hashed(Path(__file__)), "trace_policy_sha256": live.hashed(trace.POLICY),
            "dependency_sha256": {name: live.hashed(live.REPO / name) for name in dependencies},
            "threshold": {"minimum_linked_traces": MIN_TRACES, "minimum_fraction": [MIN_SUPPORT_NUMERATOR, MIN_SUPPORT_DENOMINATOR]},
            "summary": summarize(results), "by_target": {target: summarize([s for s in results if s["target"] == target])
                                                         for target in sorted({s["target"] for s in results})},
            "studies": groups, "sessions": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, required=True, action="append")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    seal = args.output.with_name(args.output.stem + "-seal.json")
    if args.output.exists() or seal.exists():
        parser.error("Choose a new output path to preserve the existing result")
    result = evaluate(args.study)
    atomic_json(args.output, result)
    atomic_json(seal, {"evaluation_sha256": live.hashed(args.output)})
    print(json.dumps({"output": str(args.output), "sha256": live.hashed(args.output), "summary": result["summary"]}))
