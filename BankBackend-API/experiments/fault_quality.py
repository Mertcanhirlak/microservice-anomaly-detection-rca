"""Fault-specific HTTP/receipt checks; these never consume model predictions."""
import re
from collections import Counter
from datetime import datetime, timezone

from experiments.protocol import build_plan


def iso_ns(value):
    match = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?(Z|[+-]\d\d:\d\d)", value)
    if not match:
        raise ValueError("Invalid timestamp")
    seconds = datetime.fromisoformat(match[1]+match[3].replace("Z", "+00:00"))-datetime(1970, 1, 1, tzinfo=timezone.utc)
    return (seconds.days*86400+seconds.seconds)*1_000_000_000+int((match[2] or "").ljust(9, "0"))


def audit_http(config, manifest, rows, receipt):
    plan = build_plan(config)
    expected = {row["seq"]: row for row in plan}
    errors, seen, statuses = [], set(), Counter()
    begin, end = manifest["fault_start_unix_ns"], manifest["fault_end_unix_ns"]
    measurement = manifest["measurement_start_unix_ns"]
    fault = config["fault"]
    if begin != measurement+fault["start_seconds"]*1_000_000_000 or end != begin+fault["duration_seconds"]*1_000_000_000:
        errors.append("fault_timing_differs_from_config")
    invalid_requests, observed_errors, interior_transfers = [], 0, 0
    for row in rows:
        seq = row.get("seq")
        item = expected.get(seq)
        valid = item is not None and seq not in seen and all(row.get(key) == value for key, value in item.items())
        seen.add(seq)
        start, finish = row.get("started_unix_ns"), row.get("finished_unix_ns")
        valid = valid and type(start) is int and type(finish) is int and finish >= start
        if not valid:
            invalid_requests.append(seq)
            continue
        valid = row.get("outcome") == "http" and row.get("scheduled_unix_ns") == measurement+row["offset_ns"]
        code = row.get("http_status")
        statuses[str(code)] += 1
        overlap = start < end and finish > begin
        transfer_error = fault["kind"] == "error" and row["action"] == "transfer"
        if code == 503:
            valid = valid and transfer_error and overlap
            observed_errors += 1
        elif code == 200:
            # A request wholly within the treatment cannot have reached the
            # server outside it; straddling requests may legitimately succeed.
            if transfer_error and start >= begin and finish <= end:
                valid = False
        else:
            valid = False
        interior_transfers += transfer_error and start >= begin and finish <= end
        if not valid:
            invalid_requests.append(seq)
    if len(rows) != len(plan) or seen != set(expected):
        errors.append("request_inventory_differs_from_plan")
    if invalid_requests:
        errors.append("unexpected_http_or_request_timing")
    try:
        first, last, written = (iso_ns(receipt[name]) for name in ("firstAppliedAtUtc", "lastAppliedAtUtc", "recordedAtUtc"))
        if (receipt["leaseId"] != manifest["fault_lease_id"] or receipt["service"] != fault["target"] or
                type(receipt["hitCount"]) is not int or receipt["hitCount"] < 1 or not begin <= first <= last < end or written < last):
            errors.append("fault_receipt_identity_or_time_invalid")
        if fault["kind"] == "error" and receipt["hitCount"] != observed_errors:
            errors.append("receipt_hits_differ_from_observed_503")
    except (KeyError, ValueError, TypeError):
        errors.append("invalid_fault_receipt")
    if fault["kind"] == "error" and observed_errors == 0:
        errors.append("no_injected_503_observed")
    return {"passed": not errors, "errors": errors, "invalid_request_sequences": invalid_requests,
        "planned_requests": len(plan), "measured_requests": sum(row["offset_ns"] >= 0 for row in plan),
        "generator_drops": sum(row.get("outcome") == "generator_drop" for row in rows),
        "all_http_status_counts": dict(statuses), "observed_503": observed_errors,
        "interior_transfer_requests": interior_transfers, "receipt": receipt,
        "boundary_policy": "503 allowed only for transfer request intervals overlapping injection; fully interior transfers must fail"}
