"""Evaluate the Jaeger checks against a single trace snapshot."""

import time
from urllib.error import URLError

SERVICES = {"bank-gateway", "bank-transfer", "bank-account", "bank-customer", "bank-risk"}
EXPECTED_PATH = ["bank-account", "bank-transfer", "bank-gateway"]


def evaluate_trace(document, minimum_account_seconds):
    trace = document["data"][0]
    spans = {span["spanID"]: span for span in trace["spans"]}
    services = {key: value["serviceName"] for key, value in trace["processes"].items()}
    observed = {services[span["processID"]] for span in spans.values()}
    account_servers = [span for span in spans.values() if services[span["processID"]] == "bank-account"
                       and any(tag["key"] == "span.kind" and tag["value"] == "server" for tag in span["tags"])]
    account = max(account_servers, key=lambda span: span["duration"], default=None)
    path, stopped = account_path(account, spans, services, trace["traceID"])
    checks = [
        ("five services", observed >= SERVICES, sorted(observed)),
        ("account server span", account is not None, None),
        ("cross-service ancestry", not stopped and path == EXPECTED_PATH,
         {"services_from_account": path, **stopped}),
    ]
    if minimum_account_seconds:
        duration = account["duration"] if account is not None else None
        checks.append(("account delay in trace", duration is not None and duration >= minimum_account_seconds * 1_000_000,
                       {"account_duration_microseconds": duration}))
    return checks


def account_path(account, spans, services, trace_id):
    cursor, seen, path = account, set(), []
    while cursor is not None:
        identifier = cursor["spanID"]
        if identifier in seen:
            return path, {"cycle_span": identifier}
        seen.add(identifier)
        service = services[cursor["processID"]]
        if not path or service != path[-1]:
            path.append(service)
        parents = [ref for ref in cursor.get("references", []) if ref["refType"] == "CHILD_OF"]
        if not parents:
            return path, {}
        if len(parents) != 1 or parents[0].get("traceID", trace_id) != trace_id:
            return path, {"invalid_parent_of": identifier}
        parent = parents[0]["spanID"]
        cursor = spans.get(parent)
        if cursor is None:
            return path, {"missing_parent": parent}
    return path, {}


def wait_for_trace(read_trace, minimum_account_seconds=0, *, timeout_seconds=30):
    """Poll until all checks pass or return the last available snapshot for diagnostics."""
    deadline = time.monotonic() + timeout_seconds
    last_document, checks, polls = None, [], 0
    while (remaining := deadline - time.monotonic()) > 0:
        polls += 1
        try:
            document = read_trace(min(remaining, 5))
        except TimeoutError:
            document = None
        except URLError as error:
            if not isinstance(error.reason, TimeoutError):
                raise
            document = None
        if isinstance(document, dict) and document.get("data"):
            last_document = document
            checks = evaluate_trace(document, minimum_account_seconds)
            if all(passed for _, passed, _ in checks):
                break
        pause = min(1, deadline - time.monotonic())
        if pause > 0:
            time.sleep(pause)
    return last_document, checks, polls
