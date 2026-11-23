"""Live HTTP source policy with affirmative evidence for a local Transfer 503."""

from collections import defaultdict


TRANSFER_RESPONSE_STAGE = "bank.transfer.response_stage"
LEGACY_POLICY_VERSION = "transfer-response-stage-v1"
POLICY_VERSION = "transfer-response-stage-v2"


def is_gateway_error(row, scope):
    from scripts.evaluate_http_error_sources import GATEWAY, http_status

    return row["service"] == GATEWAY and row["kind"] == 2 and row["scope_name"] == scope and 500 <= http_status(row) < 600


def live_http_evidence(spans, start, end, scope, *, guard_transfer, conflicts):
    from scripts.evaluate_http_error_sources import window_evidence

    evaluate = guarded_http_evidence if guard_transfer else window_evidence
    conflicted_traces, conflicting_gateway_errors = conflicts
    if not conflicted_traces:
        return evaluate(spans, start, end, scope)

    # Exclude the whole trace. Removing only the ambiguous span could turn a
    # propagated error into an apparently local response.
    trusted = {}
    excluded = set(conflicting_gateway_errors)
    for key, row in spans.items():
        trace_id, _ = key
        if trace_id not in conflicted_traces:
            trusted[key] = row
        elif is_gateway_error(row, scope) and start < row["start_unix_ns"] + row["duration_ns"] <= end:
            excluded.add(trace_id)

    evidence = evaluate(trusted, start, end, scope)
    if excluded:
        evidence["gateway_5xx_traces"] += len(excluded)
        evidence["trace_outcomes"]["conflicting_duplicate"] = len(excluded)
        if evidence["status"] == "no_gateway_5xx":
            evidence["status"] = "insufficient_support"
    return evidence


def guarded_http_evidence(spans, start, end, scope):
    # The existing evaluator is also imported by validation, which uses the stream.
    from scripts.evaluate_http_error_sources import GATEWAY, http_status, window_evidence

    evidence = window_evidence(spans, start, end, scope)
    if evidence["candidate"] != "bank-transfer":
        return evidence

    gateway_errors = set()
    transfer_errors = defaultdict(list)
    for (trace_id, _), row in spans.items():
        if row["kind"] != 2 or row["scope_name"] != scope:
            continue
        status = http_status(row)
        finished = row["start_unix_ns"] + row["duration_ns"]
        if row["service"] == GATEWAY and 500 <= status < 600 and start < finished <= end:
            gateway_errors.add(trace_id)
        if row["service"] == "bank-transfer" and 500 <= status < 600:
            transfer_errors[trace_id].append(row)

    unproven = 0
    for trace_id in gateway_errors:
        errors = transfer_errors[trace_id]
        # The base rule has already verified a unique Transfer server on each error path.
        if any(http_status(row) == 503 and row.get(TRANSFER_RESPONSE_STAGE) != "before_handler" for row in errors):
            unproven += 1
    if not unproven:
        return evidence

    proven = len(gateway_errors) - unproven
    outcomes = {"transfer_origin_unverified": unproven}
    if proven:
        outcomes["confirmed"] = proven
    return {**evidence, "candidate": None, "status": "unresolved_traces", "visible_candidate": "bank-transfer",
            "support": {"bank-transfer": proven} if proven else {}, "trace_outcomes": outcomes}
