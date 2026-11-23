"""Register and evaluate independent live application-fault pairs."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.fault_quality import iso_ns
from experiments.protocol import REPO, atomic_json, percentile
from ml_live import independent_http, validation as live
from ml_live.http_source import POLICY_VERSION, TRANSFER_RESPONSE_STAGE, guarded_http_evidence
from scripts import evaluate_http_error_sources as http, evaluate_trace_sources as trace


SIGNALS = ("application", "r2", "calibrated_pressure")
PRIMARY = "local"
METHODS = (*trace.TRACE_METHODS, "cpu")
STAGE48_HTTP_RULE_SHA256 = "49b8a41d4f18e823c79df97d17c92603c08759121ecad5c655edfa70be2cac68"


def trace_registration(*, http_chain=False):
    source = trace.DATA / "trace-source-evaluation.json"
    seal = source.with_name("trace-source-evaluation-seal.json")
    reference = live.read(source)
    implementation = Path(trace.__file__)
    live.require(reference["implementation_sha256"] == live.hashed(implementation)
                 and reference["feature_policy_sha256"] == live.hashed(trace.POLICY)
                 and live.hashed(source) == live.read(seal)["evaluation_sha256"], "Stage 46 reference or ranking changed")
    files = [source, seal, implementation, trace.POLICY, Path(__file__).resolve()]
    result = {"primary_method": PRIMARY, "comparators": [m for m in METHODS if m != PRIMARY], "rule": reference["rule"],
              "alarm_window": "first application alarm wholly within first and last confirmed application hit",
              "healthy_denominator": "all control windows and treatment prefix before the configured start"}
    if http_chain:
        replay = trace.DATA / "http-error-source-evaluation.json"
        replay_seal = replay.with_name(replay.stem + "-seal.json")
        frozen = live.read(replay)
        http_source = Path(http.__file__)
        # Compare the frozen decision code separately from the study reader. The new plan binds the entire current file below.
        rule_source, boundary, _ = http_source.read_bytes().partition(b"def evaluate(study, output):")
        live.require(live.hashed(replay) == live.read(replay_seal)["evaluation_sha256"]
                     and boundary and sha256(rule_source).hexdigest() == STAGE48_HTTP_RULE_SHA256
                     and http.MIN_TRACES == frozen["min_agreeing_gateway_5xx_traces"], "Stage 48 HTTP rule changed")
        files += [replay, replay_seal, http_source]
        result["http_chain"] = {"primary_method": "combined", "min_agreeing_gateway_5xx_traces": http.MIN_TRACES,
                                "path": ["bank-gateway", "bank-transfer", "registered target"],
                                "attribution": "first full application alarm, all planned treatment events in denominator"}
    result["bindings"] = {p.relative_to(REPO.parent).as_posix(): live.hashed(p) for p in files}
    return result


def independent_registration():
    from scripts.window_trace_loss import MASK_SEEDS, MIN_HTTP_OBSERVATIONS

    registration = trace_registration(http_chain=True)
    files = ("scripts/window_trace_loss.py", "scripts/evaluate_window_trace_loss.py", "scripts/evaluate_archive_detectors.py",
             "ml_live/independent_http.py", "ml_live/http_source.py", "infrastructure/telemetry/collector.yml",
             "infrastructure/telemetry/prometheus.yml", "ml_api/contract.json")
    registration["bindings"].update({(REPO / file).relative_to(REPO.parent).as_posix(): live.hashed(REPO / file) for file in files})
    registration["independent_analysis"] = {
        "scope": independent_http.SCOPE,
        "detectors": ["directional_robust", "reference_if"],
        "attribution": ["p95_elapsed", "http_5xx_rate", "http_chain"],
        "diagnostic_chain": POLICY_VERSION,
        "min_known_http_statuses": MIN_HTTP_OBSERVATIONS,
        "mask_fraction": 0.20,
        "mask_seeds": list(MASK_SEEDS),
        "mask_unit": "one Transfer HTTP client and its directly matched server, both ended within the fixed window",
        "paired_masks": "contiguous and random have the same count and target quotas",
        "missing_alarm": "include as an abstention in event-level attribution",
        "labels": "first and last confirmed application hits; application alarm fixes the common decision window",
        "analysis_unit": "independent event; masks are repeated observations within each event",
        "masked_summary": "report paired outcome fractions within each evaluable event and summarize all four design cells",
    }
    return registration


def window_phase(start, end, manifest, receipt):
    if receipt is None or end <= manifest["fault_start_unix_ns"]:
        return "healthy"
    if start >= manifest["fault_end_unix_ns"]:
        return "recovery"
    if start >= receipt[0] and end <= receipt[1]:
        return "intervention"
    return "boundary"


def score_capture(row, reference, scope, identities):
    run, manifest = trace.bound_run({"run": row["run_path"], "seal_sha256": row["capture_seal_sha256"]})
    config = manifest["config"]
    origin, count = manifest["measurement_start_unix_ns"], config["duration_seconds"] // 10
    receipt = None
    if config["fault"]:
        hit = live.read(run / "labels/fault-receipt.json")
        receipt = tuple(iso_ns(hit[key]) for key in ("firstAppliedAtUtc", "lastAppliedAtUtc"))
        live.require(manifest["fault_start_unix_ns"] <= receipt[0] <= receipt[1] < manifest["fault_end_unix_ns"],
                     "Unexpected intervention receipt timeline")
    windows, streaks = [], {}
    responses = live.lines(run / "live/responses.jsonl")
    for index, (entry, spans) in enumerate(zip(responses, trace.closed_spans(run, origin, count), strict=True)):
        response = entry["response"]
        start = origin + index * trace.WIDTH
        end = start + trace.WIDTH
        delivered = int(entry["delivered_unix_ns"])
        live.require(response["window_index"] == index and response["identities"] == identities
                     and int(response["window_start_unix_ns"]) == start and int(response["asof_unix_ns"]) == end
                     and delivered >= end, "Sealed response timeline differs")
        samples, edges = trace.window_evidence(spans, start, end, scope)
        ranking, streaks = trace.ranks(samples, edges, reference[trace.workload(config)], streaks)
        evidence = response["evidence"]
        windows.append({"index": index, "phase": window_phase(start, end, manifest, receipt),
                        "end_unix_ns": end, "delivered_unix_ns": delivered,
                        "signals": {name: evidence["signals"][name] for name in SIGNALS},
                        "ranking": ranking, "cpu": evidence["cpu_source_candidate"]})
    intervention = [w for w in windows if w["phase"] == "intervention"]
    first = {name: next((w for w in intervention if w["signals"][name] is True), None) for name in SIGNALS}
    gate = first["application"]
    candidates = {m: (gate["cpu"] if m == "cpu" else gate["ranking"][m]["candidate"]) if gate else None for m in METHODS}
    comparison = config["comparison_window"]
    lo = comparison["start_seconds"] * 10**9
    hi = lo + comparison["duration_seconds"] * 10**9
    requests = [r for r in live.lines(run / "requests.jsonl") if lo <= r["offset_ns"] < hi]
    return {"ordinal": row["ordinal"], "pair_id": row["pair_id"], "condition": row["condition"], "case": row["case"],
            "run_path": str(run), "capture_seal_sha256": row["capture_seal_sha256"], "receipt_hit_range_unix_ns": receipt,
            "comparison_http_counts": dict(Counter(str(r["http_status"]) for r in requests)),
            "comparison_p95_ms": percentile([r["latency_ns"] / 10**6 for r in requests], .95),
            "first_alarm": {name: {"index": w["index"], "delivery_delay_s": (w["delivered_unix_ns"] - receipt[0]) / 10**9}
                            if w else None for name, w in first.items()},
            "candidates_at_application_alarm": candidates, "windows": windows}


def summarize(sessions):
    treatment = [s for s in sessions if s["condition"] == "treatment"]
    window_counts = {}
    for phase in ("healthy", "intervention", "boundary", "recovery"):
        windows = [w for s in sessions for w in s["windows"] if w["phase"] == phase]
        window_counts[phase] = {name: dict(Counter("alarm" if w["signals"][name] is True else
                                                  "clear" if w["signals"][name] is False else "unknown" for w in windows))
                                for name in SIGNALS}
    source_counts = {}
    for method in METHODS:
        outcomes = Counter()
        for row in treatment:
            candidate = row["candidates_at_application_alarm"][method]
            outcome = "abstained" if candidate is None else "correct" if candidate == row["case"]["target"] else "wrong"
            outcomes[outcome] += 1
        source_counts[method] = {name: outcomes[name] for name in ("correct", "wrong", "abstained")}
    return {"events": len(treatment), "detected_events": {name: sum(s["first_alarm"][name] is not None for s in treatment) for name in SIGNALS},
            "source_at_application_alarm": source_counts, "window_counts": window_counts}


def independent_trace_summary(analysis, summarizer, methods):
    events, controls = analysis["events"], analysis["controls"]
    by_cell = {label: summarizer(
        [event for event in events if (event["target"], event["mix"]) == (target, mix)],
        [control for control in controls if (control["target"], control["mix"]) == (target, mix)],
    ) for label, target, _, mix in independent_http.CELLS}
    within_events = []
    for event in events:
        summary = summarizer([event], [])
        count = summary["mask_pairs"]
        paired = None
        if count:
            paired = {method: {outcome: (summary["outcomes"]["contiguous"][method][outcome]
                                         - summary["outcomes"]["random"][method][outcome]) / count
                               for outcome in ("correct", "wrong", "abstained")} for method in methods}
        within_events.append({"run": event["run"], "target": event["target"], "mix": event["mix"],
                              "mask_status": event["mask_status"], "mask_pairs": count,
                              "contiguous_minus_random_fraction": paired})
    return {"by_cell": by_cell, "event_contrasts": within_events}


def evaluate(study):
    study = live.confined(study)
    plan = live.verify_plan(study)
    registration = plan.get("application_faults", {})
    chain = bool(registration.get("http_chain"))
    independent = plan["scope"] == independent_http.SCOPE
    live.require(registration == (independent_registration() if independent else trace_registration(http_chain=chain)),
                 "Independent trace rules differ")
    state, review = [live.read(study / name) for name in ("state.json", "review.json")]
    protocol_sha, state_sha, review_sha = [live.hashed(study / name) for name in ("protocol.json", "state.json", "review.json")]
    state_seal = live.read(study / "state-seal.json")
    live.require(protocol_sha == state_seal["protocol_sha256"] == review["protocol_sha256"]
                 and state_sha == state_seal["state_sha256"] == review["state_sha256"]
                 and review_sha == live.read(study / "review-seal.json")["review_sha256"]
                 and state["status"] == "completed" and review["passed"]
                 and len(state["sessions"]) == len(review["sessions"]) == len(plan["rows"]), "Incomplete or unsealed study")
    output = study / "application-fault-evaluation.json"
    binding = {"protocol_sha256": protocol_sha, "state_sha256": state_sha, "review_sha256": review_sha}
    result = existing_evaluation(output, binding)
    if result is None:
        reference = live.read(trace.DATA / "trace-source-evaluation.json")
        references = {tuple(ref["workload"]): {(row["service"], row["operation"]): row["p95_ns"] for row in ref["routes"]}
                      for ref in reference["reference"]}
        scope = live.read(trace.POLICY)["bank_server_scope"]
        sessions = []
        for registered, row in zip(plan["rows"], state["sessions"], strict=True):
            live.require(row["audit"]["passed"] and all(row[key] == value for key, value in registered.items()), "Session differs from registration")
            sessions.append(score_capture(row, references, scope, plan["identities"]))
        result = {"schema": "bank-live-application-fault-evaluation/1.0", "scope": plan["scope"], **binding,
                  "primary_method": PRIMARY, "summary": summarize(sessions),
                  "by_fault_kind": {kind: summarize([s for s in sessions if s["case"]["kind"] == kind]) for kind in ("delay", "error")},
                  "sessions": sessions}
        atomic_json(output, result)
        atomic_json(study / "application-fault-evaluation-seal.json", {"evaluation_sha256": live.hashed(output)})
    report = {"output": str(output), "summary": result["summary"]}
    if independent:
        from scripts import evaluate_archive_detectors, evaluate_window_trace_loss

        analysis_binding = {"study_binding": {**binding, "application_evaluation_sha256": live.hashed(output)},
                            "scope": independent_http.SCOPE}
        for name, analyzer in (("window-trace-loss", evaluate_window_trace_loss), ("detector-replay", evaluate_archive_detectors)):
            destination = study / (name + ".json")
            analysis = existing_evaluation(destination, analysis_binding)
            if analysis is None:
                analysis = {**analyzer.evaluate([study]), **analysis_binding}
                if name == "window-trace-loss":
                    analysis.update(independent_trace_summary(analysis, analyzer.summarize,
                                                              (*analyzer.DECLARED_METHODS, analyzer.DIAGNOSTIC)))
                else:
                    analysis["by_cell"] = {label: {method: analyzer.summarize(
                        [session for session in analysis["sessions"] if (session["target"], session["mix"]) == (target, mix)],
                        method) for method in analyzer.METHODS} for label, target, _, mix in independent_http.CELLS}
                atomic_json(destination, analysis)
                atomic_json(destination.with_name(destination.stem + "-seal.json"), {"evaluation_sha256": live.hashed(destination)})
            report[name] = {"output": str(destination), "summary": analysis["summary"]}
    elif plan["scope"] == live.GUARDED_HTTP_CHECK_SCOPE:
        output_guard = study / "guarded-http-source-evaluation.json"
        guard_binding = {**binding, "baseline_sha256": live.hashed(output)}
        guarded = existing_evaluation(output_guard, guard_binding)
        if guarded is None:
            guarded = evaluate_guarded(result["sessions"], guard_binding)
            atomic_json(output_guard, guarded)
            atomic_json(study / "guarded-http-source-evaluation-seal.json", {"evaluation_sha256": live.hashed(output_guard)})
        report["guarded_http"] = {"output": str(output_guard), "summary": guarded["summary"]}
    elif chain:
        http_output = study / "http-error-source-evaluation.json"
        previous = existing_evaluation(http_output, {"baseline_sha256": live.hashed(output), "implementation_sha256": live.hashed(http.__file__)})
        report["http_chain"] = {"output": str(http_output),
                                "summary": previous["summary"] if previous is not None else http.evaluate(study, http_output)}
    return report


def evaluate_guarded(sessions, binding):
    scope = live.read(trace.POLICY)["bank_server_scope"]
    events = []
    control_candidates = 0
    for session in sessions:
        run, manifest = trace.bound_run({"run": session["run_path"], "seal_sha256": session["capture_seal_sha256"]})
        responses = list(live.lines(run / "live/responses.jsonl"))
        if session["condition"] == "control":
            control_candidates += sum(r["http_source"]["candidate"] is not None for r in responses)
            continue
        target = session["case"]["target"]
        gate = session["first_alarm"]["application"]
        event = {"target": target, "ordinal": session["ordinal"], "first_application_alarm": gate}
        events.append(event)
        if gate is None:
            continue
        origin = manifest["measurement_start_unix_ns"]
        end = origin + (gate["index"] + 1) * trace.WIDTH
        start = end - trace.WIDTH
        spans = next(rows for i, rows in enumerate(trace.closed_spans(run, origin, len(responses))) if i == gate["index"])
        live_window = responses[gate["index"]]
        live.require(live_window.get("http_source_policy") == POLICY_VERSION, "Live source policy differs")
        complete = guarded_http_evidence(spans, start, end, scope)
        live.require(complete == live_window["http_source"], "Guarded replay and live source evidence differ")
        event.update(complete=complete, loss=replay_link_loss(spans, start, end, scope, target))
    complete_correct = sum(e.get("complete", {}).get("candidate") == e["target"] for e in events)
    loss_checks = sum(e.get("loss", {}).get("passed", False) for e in events)
    return {"schema": "bank-guarded-http-source-evaluation/1.0", **binding, "policy": POLICY_VERSION,
            "summary": {"events": len(events), "complete_correct": complete_correct,
                        "link_loss_checks_passed": loss_checks, "control_candidate_windows": control_candidates,
                        "passed": len(events) == complete_correct == loss_checks == 3 and control_candidates == 0},
            "events": events}


def replay_link_loss(spans, start, end, scope, target):
    roots = {tid for (tid, _), row in spans.items()
             if row["service"] == http.GATEWAY and row["kind"] == 2 and row["scope_name"] == scope
             and http.http_status(row) == 503 and start < trace.WindowStream.event_time("traces", row) <= end}
    caller = "bank-gateway" if target == "bank-transfer" else "bank-transfer"
    pairs = []
    for key, row in spans.items():
        if key[0] not in roots or row["service"] != target or row["kind"] != 2 or row["scope_name"] != scope or http.http_status(row) != 503:
            continue
        client_key = (key[0], row["parent_span_id"])
        client = spans.get(client_key)
        if client and client["service"] == caller and client["kind"] == 3 and http.http_status(client) == 503:
            pairs.append((client_key, key))
    stages = Counter(row.get(TRANSFER_RESPONSE_STAGE, "missing") for key, row in spans.items()
                     if key[0] in roots and row["service"] == "bank-transfer" and row["kind"] == 2
                     and row["scope_name"] == scope and http.http_status(row) == 503)
    scenarios = {}
    for name, indices in (("client_only", (0,)), ("server_only", (1,)), ("both", (0, 1))):
        dropped = {pair[i] for pair in pairs for i in indices}
        view = {key: row for key, row in spans.items() if key not in dropped}
        scenarios[name] = {"original": http.window_evidence(view, start, end, scope),
                           "guarded": guarded_http_evidence(view, start, end, scope)}
    expected_stage = "before_handler" if target == "bank-transfer" else "handler"
    expected_original = None if target == "bank-transfer" else "bank-transfer"
    passed = (len(roots) >= http.MIN_TRACES and Counter(pair[0][0] for pair in pairs) == Counter(roots)
              and stages == {expected_stage: len(roots)}
              and scenarios["both"]["original"]["candidate"] == expected_original
              and all(value["guarded"]["candidate"] is None for value in scenarios.values()))
    return {"passed": passed, "gateway_503_traces": len(roots), "matched_links": len(pairs),
            "transfer_response_stages": dict(stages), "scenarios": scenarios}


def existing_evaluation(output, bindings):
    seal = output.with_name(output.stem + "-seal.json")
    if not output.exists() and not seal.exists():
        return None
    live.require(output.is_file() and seal.is_file() and live.hashed(output) == live.read(seal)["evaluation_sha256"],
                 f"Existing evaluation is incomplete or changed: {output.name}")
    document = live.read(output)
    live.require(all(document[key] == value for key, value in bindings.items()), f"Existing evaluation binding differs: {output.name}")
    return document


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "evaluate"))
    parser.add_argument("--study", type=Path)
    parser.add_argument("--http-chain", action="store_true", help="Register two-hop HTTP 503 scenarios")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--risk-pair", action="store_true", help="Register only the two-session Risk HTTP technical check")
    modes.add_argument("--guarded-http-check", action="store_true", help="Register the six-session guarded HTTP technical check")
    modes.add_argument("--independent-http-study", action="store_true", help="Register twelve independent Account/Risk HTTP 503 pairs")
    parser.add_argument("--guarded-http-profile", choices=tuple(live.GUARDED_HTTP_PROFILES),
                        help="Choose the workload profile for a new guarded HTTP check")
    args = parser.parse_args()
    if args.action == "evaluate" and args.study is None:
        parser.error("--study is required for evaluate")
    if (args.risk_pair or args.guarded_http_check or args.independent_http_study) and args.action != "plan":
        parser.error("Study modes are only valid for plan")
    if args.guarded_http_profile and not args.guarded_http_check:
        parser.error("--guarded-http-profile requires --guarded-http-check")
    if args.action == "plan":
        registration = (independent_registration() if args.independent_http_study else
                        trace_registration(http_chain=args.http_chain or args.risk_pair or args.guarded_http_check))
        result = live.new_plan(application_faults=registration, risk_pair=args.risk_pair, guarded_http_check=args.guarded_http_check,
                               guarded_http_profile=args.guarded_http_profile or "write-heavy",
                               independent_http_study=args.independent_http_study)
    else:
        result = evaluate(args.study)
    print(json.dumps(result, ensure_ascii=False))
