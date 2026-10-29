import json
import math
from pathlib import Path

import pyarrow.parquet as pq
from experiments.archive import identifier


def jsonl(path):
    with Path(path).open(encoding="utf-8") as source:
        for line in source:
            if line.strip():
                yield json.loads(line)


def service_name(name, system):
    # Explicit alias confirmed by the downloaded OB metric/trace service lists.
    return "frontend" if system == "ob" and name == "frontendservice" else name


def metric_value(value):
    if value is None:
        return {"value_int": None, "value_float": None, "observed": False, "missing_reason": "source_null"}
    if isinstance(value, str) or not math.isfinite(value):
        return {"value_int": None, "value_float": None, "observed": False, "missing_reason": "source_non_finite"}
    return {"value_int": value if isinstance(value, int) else None,
        "value_float": value if isinstance(value, float) else None, "observed": True, "missing_reason": None}


def bank_metrics(run):
    for row in jsonl(run / "normalized/metric-points.jsonl"):
        distribution = row.get("distribution") or {}
        numeric = metric_value(row["value"])
        if distribution:
            numeric.update(observed=True, missing_reason=None)
        yield {"timestamp_unix_ns": row["time_unix_ns"], "start_unix_ns": row["start_time_unix_ns"],
            "service": row["service_name"], "instance": row["service_instance_id"], "metric": row["name"],
            "unit": row["unit"], "semantics": row["kind"], "temporality_raw": str(row["temporality"]) if row["temporality"] is not None else None,
            "monotonic": row["is_monotonic"], "scope_name": row["scope_name"], "scope_version": row["scope_version"],
            "attributes_json": json.dumps(row["attributes"], sort_keys=True, ensure_ascii=False),
            "distribution_json": json.dumps(distribution, sort_keys=True) if distribution else None, **numeric}


def bank_spans(run):
    scopes = {}
    for document in jsonl(run / "raw/traces.otlp.jsonl"):
        for resource in document.get("resourceSpans", []):
            for group in resource.get("scopeSpans", []):
                scope = group.get("scope", {})
                for span in group.get("spans", []):
                    key = (identifier(span["traceId"], 32), identifier(span["spanId"], 16))
                    value = (scope.get("name"), scope.get("version"))
                    if key in scopes and scopes[key] != value:
                        raise ValueError("Ambiguous instrumentation scope for a span")
                    scopes[key] = value
    for row in jsonl(run / "normalized/spans.jsonl"):
        status = row["http_status_code"]
        scope_name, scope_version = scopes.get((row["trace_id"], row["span_id"]), (None, None))
        yield {"trace_id": row["trace_id"], "span_id": row["span_id"], "parent_span_id": row["parent_span_id"] or None,
            "service": row["service_name"], "service_raw": row["service_name"], "instance": row["service_instance_id"],
            "operation": row["name"], "kind": row["kind"], "start_unix_ns": row["start_time_unix_ns"],
            "duration_ns": row["end_time_unix_ns"]-row["start_time_unix_ns"], "duration_raw": row["end_time_unix_ns"]-row["start_time_unix_ns"],
            "duration_unit_raw": "ns", "status_raw": json.dumps(status), "status_protocol": "http" if status is not None else "unspecified",
            "error_observed": status >= 400 if status is not None else None, "otel_status_raw": str(row["status_code"]),
            "scope_name": scope_name, "scope_version": scope_version}


def rca_metrics(directory, system):
    for batch in pq.ParquetFile(directory / "metrics.parquet").iter_batches(batch_size=2048):
        for row in batch.to_pylist():
            timestamp = int(row.pop("time"))*1_000_000_000
            for column, value in row.items():
                service, metric = column.rsplit("_", 1)
                yield {"timestamp_unix_ns": timestamp, "service": service_name(service, system), "instance": None,
                    "metric": metric, "unit": None, "semantics": "provider_derived_unspecified",
                    "attributes_json": "{}", "distribution_json": None, **metric_value(value)}


def rca_spans(directory, system):
    path = directory / "traces.parquet"
    if not path.exists():
        return
    for batch in pq.ParquetFile(path).iter_batches(batch_size=8192):
        for row in batch.to_pylist():
            start = int(row["startTime"])
            if row["startTimeMillis"] is not None and int(row["startTimeMillis"]) != start//1000:
                raise ValueError("RCAEval timestamp unit disagreement")
            duration = int(row["duration"]) if row["duration"] is not None else None
            if duration is not None and duration < 0:
                raise ValueError("Negative source span duration")
            parent = row["parentSpanID"]
            yield {"trace_id": row["traceID"], "span_id": row["spanID"],
                "parent_span_id": parent if parent and set(parent) != {"0"} else None,
                "service": service_name(row["serviceName"], system), "service_raw": row["serviceName"],
                "operation": row["operationName"], "kind": None, "start_unix_ns": start*1000,
                "duration_ns": duration*1000 if duration is not None else None, "duration_raw": duration, "duration_unit_raw": "us",
                "status_raw": json.dumps(row["statusCode"]), "status_protocol": "provider_mixed_unclassified",
                "error_observed": None, "otel_status_raw": None}
