import base64
import copy
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from experiments.protocol import ARCHIVE, SERVICES, atomic_json, canonical, percentile


def attributes(items):
    def value(item):
        if "arrayValue" in item:
            return [value(child) for child in item["arrayValue"].get("values", [])]
        if "kvlistValue" in item:
            return attributes(item["kvlistValue"].get("values", []))
        if "intValue" in item:
            return int(item["intValue"])
        return next(iter(item.values()), None)
    return {item["key"]: value(item.get("value", {})) for item in items}


def identifier(value, length):
    if not value:
        return ""
    if len(value) == length and all(char in "0123456789abcdef" for char in value.lower()):
        return value.lower()
    # OTLP JSON uses hex; retain compatibility with protobuf JSON base64 IDs.
    decoded = base64.b64decode(value).hex()
    if len(decoded) != length:
        raise ValueError("Invalid trace/span ID")
    return decoded


def span_row(resource, span):
    attrs = attributes(span.get("attributes", []))
    status = span.get("status", {}).get("code", 0)
    kind = span.get("kind", 0)
    if isinstance(kind, str):
        kind = {"SPAN_KIND_INTERNAL": 1, "SPAN_KIND_SERVER": 2, "SPAN_KIND_CLIENT": 3,
                "SPAN_KIND_PRODUCER": 4, "SPAN_KIND_CONSUMER": 5}.get(kind, 0)
    return {"service_name": resource["service.name"], "service_instance_id": resource.get("service.instance.id"),
        "trace_id": identifier(span["traceId"], 32), "span_id": identifier(span["spanId"], 16),
        "parent_span_id": identifier(span.get("parentSpanId"), 16), "name": span.get("name"), "kind": kind,
        "start_time_unix_ns": int(span["startTimeUnixNano"]), "end_time_unix_ns": int(span["endTimeUnixNano"]),
        "status_code": status, "http_status_code": attrs.get("http.response.status_code", attrs.get("http.status_code")),
        "http_route": attrs.get("http.route"), "http_method": attrs.get("http.request.method", attrs.get("http.method")),
        "attributes": attrs}


def metric_row(resource, metric, kind, point, scope):
    numeric = point.get("asDouble", point.get("asInt"))
    if "asInt" in point:
        numeric = int(numeric)
    if isinstance(numeric, float) and not math.isfinite(numeric):
        numeric = str(numeric)
    body = metric[kind]
    return {"service_name": resource["service.name"], "service_instance_id": resource.get("service.instance.id"),
        "scope_name": scope.get("name"), "scope_version": scope.get("version"),
        "name": metric["name"], "unit": metric.get("unit", ""), "kind": kind,
        "time_unix_ns": int(point["timeUnixNano"]), "start_time_unix_ns": int(point.get("startTimeUnixNano", 0)),
        "temporality": body.get("aggregationTemporality"), "is_monotonic": body.get("isMonotonic"),
        "attributes": attributes(point.get("attributes", [])), "value": numeric,
        "distribution": {key: point[key] for key in ("count", "sum", "bucketCounts", "explicitBounds", "scale", "zeroCount", "positive", "negative", "quantileValues") if key in point}}


def select_batch(document, signal, start_ns, end_ns):
    """Preserve OTLP structure, selecting by actual observation time, without filling gaps."""
    resource_key, scope_key = ("resourceSpans", "scopeSpans") if signal == "traces" else ("resourceMetrics", "scopeMetrics")
    result, rows = {resource_key: []}, []
    for group in document.get(resource_key, []):
        resource = attributes(group.get("resource", {}).get("attributes", []))
        if resource.get("service.name") not in SERVICES:
            continue
        new_group = {key: copy.deepcopy(value) for key, value in group.items() if key != scope_key}
        new_group[scope_key] = []
        for scope in group.get(scope_key, []):
            new_scope = {key: copy.deepcopy(value) for key, value in scope.items() if key not in {"spans", "metrics"}}
            if signal == "traces":
                selected = [span for span in scope.get("spans", []) if int(span["startTimeUnixNano"]) <= end_ns and int(span["endTimeUnixNano"]) >= start_ns]
                if not selected:
                    continue
                new_scope["spans"] = selected
                rows.extend(span_row(resource, span) for span in selected)
            else:
                new_scope["metrics"] = []
                for metric in scope.get("metrics", []):
                    kind = next((name for name in ("gauge", "sum", "histogram", "exponentialHistogram", "summary") if name in metric), None)
                    if kind is None:
                        raise ValueError("Unsupported OTLP metric kind: " + metric["name"])
                    points = [point for point in metric[kind].get("dataPoints", []) if start_ns <= int(point["timeUnixNano"]) <= end_ns]
                    if points:
                        selected_metric = {key: copy.deepcopy(value) for key, value in metric.items() if key != kind}
                        selected_metric[kind] = {**metric[kind], "dataPoints": points}
                        new_scope["metrics"].append(selected_metric)
                        rows.extend(metric_row(resource, metric, kind, point, scope.get("scope", {})) for point in points)
                if not new_scope["metrics"]:
                    continue
            new_group[scope_key].append(new_scope)
        if new_group[scope_key]:
            result[resource_key].append(new_group)
    return result if result[resource_key] else None, rows


def extract(run, start_ns, end_ns):
    raw_dir = run / "raw"
    raw_dir.mkdir(exist_ok=True)
    normalized = run / "normalized"
    normalized.mkdir(exist_ok=True)
    summary = {"source_prefixes": [], "partial_tails": 0, "parse_errors": [], "duplicates": {}, "conflicts": {}}
    for signal in ("traces", "metrics"):
        unique, duplicates, conflicts = {}, 0, 0
        seen_sources = set()
        with (raw_dir / (signal + ".otlp.jsonl")).open("w", encoding="utf-8") as destination:
            # A second directory pass covers a rotation racing the first snapshot.
            for _ in range(2):
                for path in sorted((ARCHIVE / signal).glob("*.jsonl")):
                    try:
                        info = path.stat()
                        identity = path.name
                        if identity in seen_sources:
                            continue
                        seen_sources.add(identity)
                        with path.open("rb") as source:
                            data = source.read(info.st_size)
                    except FileNotFoundError:
                        continue
                    summary["source_prefixes"].append({"path": str(path.relative_to(ARCHIVE)), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
                    lines = data.splitlines(keepends=True)
                    for index, line in enumerate(lines):
                        if not line.endswith(b"\n") and index == len(lines) - 1:
                            summary["partial_tails"] += 1
                            continue
                        try:
                            selected, rows = select_batch(json.loads(line), signal, start_ns, end_ns)
                        except (ValueError, KeyError, TypeError) as error:
                            summary["parse_errors"].append({"path": path.name, "line": index + 1, "error": str(error)})
                            continue
                        if selected is not None:
                            destination.write(canonical(selected) + "\n")
                        for row in rows:
                            key = (row["trace_id"], row["span_id"]) if signal == "traces" else (
                                row["service_name"], row["service_instance_id"], row["scope_name"], row["scope_version"], row["name"], row["unit"], row["kind"], row["time_unix_ns"], canonical(row["attributes"]))
                            if key in unique:
                                duplicates += 1
                                if canonical(unique[key]) != canonical(row):
                                    conflicts += 1
                            else:
                                unique[key] = row
        rows = sorted(unique.values(), key=lambda row: row.get("start_time_unix_ns", row.get("time_unix_ns", 0)))
        with (normalized / ("spans.jsonl" if signal == "traces" else "metric-points.jsonl")).open("w", encoding="utf-8") as destination:
            for row in rows:
                destination.write(canonical(row) + "\n")
        summary[signal + "_count"] = len(rows)
        summary["duplicates"][signal] = duplicates
        summary["conflicts"][signal] = conflicts
    atomic_json(run / "archive-index.json", summary)
    return summary


def read_jsonl(path):
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


def fault_application_confirmed(config, receipt, lease_id):
    hits = receipt.get("hitCount")
    if not lease_id or receipt.get("leaseId") != lease_id or type(hits) is not int:
        return False
    if hits > 0:
        return True
    fault = config["fault"]
    if not (hits == 0 and config.get("accept_zero_cpu_pressure") is True and fault["kind"] == "cpu_quota"
            and receipt.get("kind") == fault["kind"] and receipt.get("service") == fault["target"]
            and receipt.get("status") == "completed"):
        return False
    active, late = (receipt.get(name, {}) for name in ("active", "late"))
    first, last = (point.get("stats", {}).get("nr_throttled") for point in (active, late))
    return (active.get("quota") == late.get("quota") == fault["quota_us"]
            and active.get("period") == late.get("period") == 100_000
            and type(first) is int and first >= 0 and first == last
            and receipt.get("throttling_delta", {}).get("nr_throttled") == 0)


def quality(run, manifest):
    errors, warnings = [], []
    rows = read_jsonl(run / "requests.jsonl")
    spans = read_jsonl(run / "normalized/spans.jsonl")
    metrics = read_jsonl(run / "normalized/metric-points.jsonl")
    begin = manifest.get("measurement_start_unix_ns", 0)
    end = manifest.get("measurement_end_unix_ns", 0)
    measured = [row for row in rows if row["offset_ns"] >= 0]
    sent = [row for row in measured if row.get("outcome") != "generator_drop"]
    drops = [row for row in measured if row.get("outcome") == "generator_drop"]
    by_trace, roots = defaultdict(set), {}
    for span in spans:
        by_trace[span["trace_id"]].add(span["service_name"])
        if span["service_name"] == "bank-gateway" and span["kind"] == 2 and span.get("http_method"):
            # YARP also emits SERVER spans. Keep the actual HTTP ingress,
            # independently of export order, rather than its proxy child.
            previous = roots.get(span["trace_id"])
            if previous is None or span["start_time_unix_ns"] < previous["start_time_unix_ns"]:
                roots[span["trace_id"]] = span
    missing = [row["seq"] for row in sent if row["trace_id"] not in roots]
    successful = [row for row in sent if row["action"] == "transfer" and 200 <= (row.get("http_status") or 0) < 300]
    incomplete = [row["seq"] for row in successful if not by_trace[row["trace_id"]] >= SERVICES]
    scope = [point for point in metrics if begin <= point["time_unix_ns"] <= end]
    counts = Counter(point["service_name"] for point in scope)
    required = {service: {name: len({point["time_unix_ns"] for point in scope if point["service_name"] == service and point["name"] == name})
        for name in ("bank.process.cpu.time", "bank.process.memory", "bank.request.duration")} for service in sorted(SERVICES)}
    if len(rows) != manifest.get("planned_request_count"):
        errors.append("request_plan_not_fully_observed")
    if missing:
        errors.append("missing_gateway_trace_roots")
    if incomplete:
        errors.append("incomplete_successful_transfer_traces")
    # A scheduled warmup request may still be executing at measurement onset.
    # Its trace is known traffic even if server/proxy work starts after begin.
    # Unknown traces remain errors; generator-drop rows grant no exemption.
    expected_traces = {row["trace_id"] for row in rows if row.get("outcome") != "generator_drop"}
    unplanned = [trace_id for trace_id, span in roots.items() if begin <= span["start_time_unix_ns"] <= end and trace_id not in expected_traces]
    if unplanned:
        errors.append("unplanned_gateway_traffic_during_measurement")
    if drops:
        errors.append("load_generator_dropped_requests")
    if not successful:
        errors.append("no_successful_transfer")
    if set(counts) != SERVICES or any(number < 3 for names in required.values() for number in names.values()):
        errors.append("insufficient_service_metric_coverage")
    metric_gaps = {}
    for service in sorted(SERVICES):
        times = sorted({point["time_unix_ns"] for point in scope if point["service_name"] == service and point["name"] == "bank.process.memory"})
        gaps = [(right-left)/1e9 for left, right in zip(times, times[1:])]
        metric_gaps[service] = max(gaps, default=None)
    if any(gap is not None and gap > 12 for gap in metric_gaps.values()):
        errors.append("metric_observation_gap_exceeds_two_export_intervals")
    if manifest.get("clock_elapsed_difference_ns", 0) > 250_000_000:
        errors.append("wall_clock_changed_relative_to_monotonic_clock")
    mismatch = [row["seq"] for row in sent if row.get("response_trace_id") and row["response_trace_id"] != row["trace_id"]]
    if mismatch:
        errors.append("trace_context_not_preserved")
    clock_bounds = [row["seq"] for row in sent if row["trace_id"] in roots and not
        row["started_unix_ns"] - 250_000_000 <= roots[row["trace_id"]]["start_time_unix_ns"] <= row["finished_unix_ns"] + 250_000_000]
    if clock_bounds:
        errors.append("server_client_clock_bounds_inconsistent")
    index = json.loads((run / "archive-index.json").read_text()) if (run / "archive-index.json").exists() else {}
    if index.get("parse_errors") or any(index.get("conflicts", {}).values()):
        errors.append("archive_parse_or_identity_conflicts")
    if manifest.get("config", {}).get("fault"):
        receipt_path = run / "labels/fault-receipt.json"
        receipt = json.loads(receipt_path.read_text()) if receipt_path.exists() else {}
        if not fault_application_confirmed(manifest["config"], receipt, manifest.get("fault_lease_id")):
            errors.append("fault_application_not_confirmed")
    if manifest.get("reconciliation", {}).get("passed") is not True:
        errors.append("database_reconciliation_failed")
    if manifest.get("cleanup", {}).get("passed") is not True:
        errors.append("fixture_cleanup_failed")
    prometheus = run / "raw/prometheus-scrapes.json"
    if not prometheus.exists():
        errors.append("prometheus_snapshot_missing")
    else:
        document = json.loads(prometheus.read_text())
        if document.get("warnings"):
            warnings.extend(document["warnings"])
    collector_failures = []
    if prometheus.exists():
        for series in json.loads(prometheus.read_text()).get("data", {}).get("result", []):
            name = series.get("metric", {}).get("__name__", "")
            if name.startswith("otelcol_") and ("send_failed" in name or "refused" in name):
                values = [float(point[1]) for point in series.get("values", [])]
                if any(right > left for left, right in zip(values, values[1:])):
                    collector_failures.append({"metric": series["metric"], "first": values[0], "last": values[-1]})
        if collector_failures:
            errors.append("collector_reported_export_or_receive_failure")
    if not manifest.get("config", {}).get("fault") and any(not 200 <= (row.get("http_status") or 0) < 300 for row in sent):
        errors.append("healthy_session_contains_failed_requests")
    if manifest.get("interrupted") or manifest.get("execution_error"):
        errors.append("session_did_not_finish_normally")
    durations = [row["latency_ns"] / 1e6 for row in sent]
    return {"schema": "bank-quality/1.0", "passed": not errors, "eligible_for_pilot_analysis": not errors,
        "sufficient_for_ml_training": False, "errors": errors, "warnings": warnings,
        "measured_requests": len(measured), "sent_requests": len(sent), "generator_drops": len(drops),
        "missing_trace_sequences": missing, "incomplete_transfer_sequences": incomplete,
        "unplanned_gateway_trace_ids": unplanned,
        "trace_context_mismatch_sequences": mismatch, "clock_bound_violation_sequences": clock_bounds,
        "trace_root_coverage": (len(sent) - len(missing)) / len(sent) if sent else None,
        "metric_points_by_service": dict(counts), "required_metric_observations": required,
        "maximum_metric_gap_seconds": metric_gaps, "collector_failure_series": collector_failures,
        "unique_spans": len(spans), "unique_metric_points": len(metrics),
        "http_status_counts": dict(Counter(str(row.get("http_status")) for row in sent)),
        "latency_ms": {"p50": percentile(durations, .5), "p95": percentile(durations, .95)},
        "maximum_dispatch_lag_ms": max((row.get("dispatch_lag_ns", 0) / 1e6 for row in sent), default=None)}
