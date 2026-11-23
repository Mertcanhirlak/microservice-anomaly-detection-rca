"""Replay HTTP 5xx source evidence from a sealed application-fault study."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.protocol import REPO, atomic_json
from ml_live import validation as live
from scripts import evaluate_trace_sources as trace


GATEWAY = "bank-gateway"
HTTP_CLIENT_SCOPE = "System.Net.Http"
MIN_TRACES = 5
MASKS = {"complete": None, "missing_transfer_server": ("bank-transfer", 2),
         "missing_gateway_client": (GATEWAY, 3)}


def http_status(row):
    return int(row["status_raw"]) if row["status_protocol"] == "http" else 0


def trace_origin(spans, root_id, scope):
    """Return the terminal 5xx server on one fully linked HTTP error path."""
    if spans[root_id]["parent_span_id"] in spans:
        return None, "invalid_gateway_root"
    children = defaultdict(list)
    for span_id, row in spans.items():
        if span_id == root_id:
            continue
        parent = row["parent_span_id"]
        if parent not in spans:
            return None, "missing_parent"
        children[parent].append(span_id)
    linked, pending = set(), [root_id]
    while pending:
        node = pending.pop()
        if node in linked:
            return None, "invalid_tree"
        linked.add(node)
        pending.extend(children[node])
    if linked != spans.keys():
        return None, "invalid_tree"

    servers = {sid for sid, row in spans.items() if row["kind"] == 2 and row["scope_name"] == scope}
    code = http_status(spans[root_id])
    failed_servers = {sid for sid in servers if 500 <= http_status(spans[sid]) < 600}
    outgoing = defaultdict(list)
    for client_id, row in spans.items():
        if row["kind"] != 3 or (row["scope_name"] != HTTP_CLIENT_SCOPE and row["status_protocol"] != "http"):
            continue
        parent = row["parent_span_id"]
        while parent in spans and spans[parent]["service"] == row["service"]:
            if parent in servers:
                outgoing[parent].append(client_id)
                break
            parent = spans[parent]["parent_span_id"]
        else:
            return None, "missing_client_owner"

    chain = [root_id]
    while True:
        server = chain[-1]
        uncertain = [sid for sid in outgoing[server] if not
                     (200 <= http_status(spans[sid]) < 400 and spans[sid]["otel_status_raw"] != "2")]
        if not uncertain:
            break
        if len(uncertain) != 1 or http_status(spans[uncertain[0]]) != code:
            return None, "ambiguous_downstream"
        downstream = [sid for sid in children[uncertain[0]] if sid in servers]
        if len(downstream) != 1:
            return None, "unconfirmed_downstream"
        child = downstream[0]
        if http_status(spans[child]) != code or spans[child]["service"] == spans[server]["service"]:
            return None, "inconsistent_downstream"
        chain.append(child)
    if len(chain) < 2:
        return None, "no_cross_service_confirmation"
    if set(chain) != failed_servers:
        return None, "multiple_error_paths"
    return spans[chain[-1]]["service"], "confirmed"


def window_evidence(spans, start, end, scope, mask=None):
    roots = defaultdict(list)
    for (trace_id, span_id), row in spans.items():
        if (row["service"] == GATEWAY and row["kind"] == 2 and row["scope_name"] == scope
                and 500 <= http_status(row) < 600 and start < row["start_unix_ns"] + row["duration_ns"] <= end):
            roots[trace_id].append(span_id)
    traces = defaultdict(dict)
    for (trace_id, span_id), row in spans.items():
        if trace_id in roots and (row["service"], row["kind"]) != mask:
            traces[trace_id][span_id] = row
    support, reasons = Counter(), Counter()
    for trace_id, root_ids in roots.items():
        service, reason = (trace_origin(traces[trace_id], root_ids[0], scope) if len(root_ids) == 1
                           else (None, "multiple_gateway_errors"))
        reasons[reason] += 1
        if service:
            support[service] += 1
    candidate = None
    if not roots:
        status = "no_gateway_5xx"
    elif len(support) > 1:
        status = "conflicting_origins"
    elif reasons["confirmed"] != len(roots):
        status = "unresolved_traces"
    elif len(roots) < MIN_TRACES:
        status = "insufficient_support"
    else:
        status = "confirmed"
        candidate = next(iter(support))
    return {"candidate": candidate, "status": status, "gateway_5xx_traces": len(roots),
            "support": dict(support), "trace_outcomes": dict(reasons)}


def evaluate(study, output):
    study = live.confined(study)
    protocol, state, review, previous = (study / name for name in
        ("protocol.json", "state.json", "review.json", "application-fault-evaluation.json"))
    plan, collection, technical, baseline = map(live.read, (protocol, state, review, previous))
    hashes = {name: live.hashed(path) for name, path in (("protocol_sha256", protocol), ("state_sha256", state), ("review_sha256", review))}
    for path, key in ((protocol, "protocol_sha256"), (state, "state_sha256"), (review, "review_sha256"), (previous, "evaluation_sha256")):
        seal = path.with_name(path.stem + "-seal.json")
        live.require(live.hashed(path) == live.read(seal)[key], f"Broken input seal: {path.name}")
    risk_pair = plan["scope"] == live.RISK_HTTP_CHECK_SCOPE
    expected_sessions = 2 if risk_pair else 8
    live.require(all(baseline[k] == v for k, v in hashes.items()) and collection["status"] == "completed"
                 and technical["passed"] and all(len(doc[key]) == expected_sessions for doc, key in
                 ((plan, "rows"), (collection, "sessions"), (technical, "sessions"), (baseline, "sessions"))),
                 "Incomplete application-fault study")
    bindings = plan["application_faults"]["bindings"]
    live.require(all(bindings[path.relative_to(REPO.parent).as_posix()] == live.hashed(path)
                     for path in (trace.POLICY, Path(trace.__file__))), "Bound trace policy or journal reader changed")
    scope = live.read(trace.POLICY)["bank_server_scope"]
    sessions = []
    for prior, saved in zip(baseline["sessions"], collection["sessions"], strict=True):
        live.require(prior["ordinal"] == saved["ordinal"] and prior["run_path"] == saved["run_path"]
                     and prior["capture_seal_sha256"] == saved["capture_seal_sha256"] and saved["audit"]["passed"], "Capture binding differs")
        run, manifest = trace.bound_run({"run": prior["run_path"], "seal_sha256": prior["capture_seal_sha256"]})
        origin = manifest["measurement_start_unix_ns"]
        windows = []
        for window, spans in zip(prior["windows"], trace.closed_spans(run, origin, len(prior["windows"])), strict=True):
            start = origin + window["index"] * trace.WIDTH
            evidence = {mode: window_evidence(spans, start, start + trace.WIDTH, scope, mask) for mode, mask in MASKS.items()}
            observed = evidence["complete"]
            local = window["ranking"]["local"]["candidate"]
            source = observed["candidate"] if observed["gateway_5xx_traces"] else local
            windows.append({"index": window["index"], "phase": window["phase"], "application_alarm": window["signals"]["application"],
                            "latency_candidate": local, "http": evidence,
                            "combined_candidate": source if window["signals"]["application"] is True else None})
        sessions.append({"ordinal": prior["ordinal"], "condition": prior["condition"], "case": prior["case"], "windows": windows})
    events = []
    for session in sessions:
        if session["condition"] != "treatment":
            continue
        gate = next((w for w in session["windows"] if w["phase"] == "intervention" and w["application_alarm"] is True), None)
        events.append({"ordinal": session["ordinal"], "case": session["case"], "first_application_alarm": gate})
    totals = {}
    for method in ("latency", "http", "combined"):
        counts = Counter()
        for event in events:
            gate = event["first_application_alarm"]
            candidate = None
            if gate:
                candidate = gate["http"]["complete"]["candidate"] if method == "http" else gate[method + "_candidate"]
            counts["abstained" if candidate is None else "correct" if candidate == event["case"]["target"] else "wrong"] += 1
        totals[method] = {key: counts[key] for key in ("correct", "wrong", "abstained")}
    windows = [w for session in sessions for w in session["windows"]]
    summary = {"window_count": len(windows), "events": len(events), "first_alarm": totals,
               "healthy_windows": sum(w["phase"] == "healthy" for w in windows),
               "healthy_http_candidates": sum(w["phase"] == "healthy" and w["http"]["complete"]["candidate"] is not None for w in windows),
               "http_candidates_by_mode": {mode: dict(Counter(w["phase"] for w in windows if w["http"][mode]["candidate"])) for mode in MASKS}}
    atomic_json(output, {"schema": "bank-http-error-source-replay/1.0",
                         "scope": plan["scope"] if risk_pair else "offline development", "study": str(study),
                         "baseline_sha256": live.hashed(previous), "implementation_sha256": live.hashed(__file__),
                         "min_agreeing_gateway_5xx_traces": MIN_TRACES, "masks": MASKS,
                         "summary": summary, "events": events, "sessions": sessions})
    atomic_json(output.with_name(output.stem + "-seal.json"), {"evaluation_sha256": live.hashed(output)})
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    live.require(output.is_relative_to((REPO.parent / "validation").resolve())
                 and not output.exists() and not output.with_name(output.stem + "-seal.json").exists(), "Choose a fresh validation output")
    print(json.dumps(evaluate(args.study, output), ensure_ascii=False))
