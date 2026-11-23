"""Convert OTLP using the same archive/common semantics as sealed datasets."""

import json

from experiments.archive import attributes, metric_row, span_row
from experiments.protocol import SERVICES
from ml_data.readers import metric_value
from ml_live.http_source import TRANSFER_RESPONSE_STAGE


def records(document, signal):
    if signal == "metrics":
        for resource_group in document.get("resourceMetrics", []):
            resource = attributes(resource_group.get("resource", {}).get("attributes", []))
            if resource.get("service.name") not in SERVICES:
                continue
            for group in resource_group.get("scopeMetrics", []):
                scope = group.get("scope", {})
                for metric in group.get("metrics", []):
                    kind = next((n for n in ("gauge", "sum", "histogram", "exponentialHistogram", "summary") if n in metric), None)
                    if kind is None:
                        raise ValueError("Unsupported OTLP metric kind")
                    for point in metric[kind].get("dataPoints", []):
                        row = metric_row(resource, metric, kind, point, scope)
                        distribution = row.get("distribution") or {}
                        numeric = metric_value(row["value"])
                        if distribution:
                            numeric.update(observed=True, missing_reason=None)
                        yield {"timestamp_unix_ns": row["time_unix_ns"], "start_unix_ns": row["start_time_unix_ns"],
                            "service": row["service_name"], "instance": row["service_instance_id"], "metric": row["name"],
                            "unit": row["unit"], "semantics": row["kind"],
                            "temporality_raw": str(row["temporality"]) if row["temporality"] is not None else None,
                            "monotonic": row["is_monotonic"], "scope_name": row["scope_name"], "scope_version": row["scope_version"],
                            "attributes_json": json.dumps(row["attributes"], sort_keys=True, ensure_ascii=False),
                            "distribution_json": json.dumps(distribution, sort_keys=True) if distribution else None, **numeric}
    elif signal == "traces":
        for resource_group in document.get("resourceSpans", []):
            resource = attributes(resource_group.get("resource", {}).get("attributes", []))
            if resource.get("service.name") not in SERVICES:
                continue
            for group in resource_group.get("scopeSpans", []):
                scope = group.get("scope", {})
                for raw in group.get("spans", []):
                    row = span_row(resource, raw)
                    status = row["http_status_code"]
                    duration = row["end_time_unix_ns"] - row["start_time_unix_ns"]
                    stage = row["attributes"].get(TRANSFER_RESPONSE_STAGE)
                    yield {"trace_id": row["trace_id"], "span_id": row["span_id"], "parent_span_id": row["parent_span_id"] or None,
                        "service": row["service_name"], "service_raw": row["service_name"], "instance": row["service_instance_id"],
                        "operation": row["name"], "kind": row["kind"], "start_unix_ns": row["start_time_unix_ns"],
                        "duration_ns": duration, "duration_raw": duration, "duration_unit_raw": "ns",
                        "status_raw": json.dumps(status), "status_protocol": "http" if status is not None else "unspecified",
                        "error_observed": status >= 400 if status is not None else None, "otel_status_raw": str(row["status_code"]),
                        "scope_name": scope.get("name"), "scope_version": scope.get("version"),
                        **({TRANSFER_RESPONSE_STAGE: stage} if row["service_name"] == "bank-transfer"
                           and row["kind"] == 2 and stage in ("before_handler", "handler") else {})}
    else:
        raise ValueError("Unknown signal")
