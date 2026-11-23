"""Validate causal aggregates and compute all decisions on the server."""

from datetime import datetime, timezone
import math
from pathlib import Path

import joblib

from experiments.protocol import REPO, digest
from ml_models import two_day_inputs as inputs, two_day_study as r2
from ml_models.evidence_fusion import fuse_window
from ml_models.study import environment
from ml_models.v2_detectors import STRUCTURAL_ISSUES, combine_decisions, guard_eligibility

REQUEST_SCHEMA = "bank-ml-window/1.0"
RESPONSE_SCHEMA = "bank-ml-analysis/1.0"
NS = 1_000_000_000
CONTRACT = Path(__file__).with_name("contract.json")
FEATURES = ("cpu_cores", "memory_bytes", "request_rate", "trace_latency_p50_seconds", "trace_error_fraction",
            "history_cpu_cores", "history_trace_latency_p50_seconds")
QUALITY_NAMES = {*FEATURES, "trace_latency_p95_seconds", "trace_server_rate", "trace_status_coverage", "histogram_latency_p95_seconds", "trace"}


class RequestError(ValueError):
    pass


def object_fields(value, allowed, name):
    if type(value) is not dict or set(value) - set(allowed):
        raise RequestError(f"{name}: invalid object or unknown fields")
    return value


def number(value, name, maximum=None):
    if value is None:
        return None
    if type(value) not in (int, float) or value < 0 or value > 1e100 or not math.isfinite(value) or (maximum is not None and value > maximum):
        raise RequestError(f"{name}: expected a finite nonnegative number or null")
    return value


def timestamp(value, name, optional=False):
    if value is None and optional:
        return None
    if type(value) is not str or not value.isascii() or not value.isdecimal() or not 1 <= len(value) <= 20:
        raise RequestError(f"{name}: nanoseconds must be a decimal string")
    parsed = int(value)
    if not 0 < parsed < 10**20:
        raise RequestError(f"{name}: timestamp out of range")
    return parsed


def quality(value, asof):
    value = object_fields(value, ("counts", "last", "instances", "issues"), "quality")
    counts = object_fields(value.get("counts", {}), QUALITY_NAMES, "quality.counts")
    issues = value.get("issues", {})
    if type(issues) is not dict or len(issues) > 32 or any(type(k) is not str or len(k) > 80 for k in issues):
        raise RequestError("quality.issues: invalid counters")
    if any(type(v) is not int or not 0 <= v <= 10**9 for v in [*counts.values(), *issues.values()]):
        raise RequestError("quality counters must be nonnegative integers")
    instances = value.get("instances", [])
    if type(instances) is not list or len(instances) > 16 or any(type(v) is not str or not 1 <= len(v) <= 128 for v in instances):
        raise RequestError("quality.instances: invalid identities")
    if len(set(instances)) != len(instances):
        raise RequestError("quality.instances: duplicate identity")
    last = object_fields(value.get("last", {}), QUALITY_NAMES, "quality.last")
    last = {k: timestamp(v, f"quality.last.{k}", optional=True) for k, v in last.items()}
    if any(v is not None and v > asof for v in last.values()):
        raise RequestError("Future observation in quality metadata")
    return {"counts": dict(counts), "issues": dict(issues), "instances": instances, "last": last}


def system(values):
    return combine_decisions(list(values))


class FrozenInference:
    def __init__(self):
        self.contract = inputs.read(CONTRACT)
        c = self.contract
        self.bundle = (REPO / c["model_bundle"]).resolve()
        trace = (REPO / c["trace_policy"]).resolve()
        cpu = (REPO / c["cpu_calibration"]).resolve()
        for path, expected in ((self.bundle / "manifest.json", c["model_manifest_sha256"]),
                               (trace, c["trace_policy_sha256"]), (cpu, c["cpu_calibration_sha256"]),
                               (REPO / "ml_models/evidence_fusion.py", c["fusion_sha256"])):
            if inputs.file_hash(path) != expected:
                raise ValueError("Frozen deployment input changed: " + path.name)
        r2.verify_bundle(self.bundle)
        manifest = inputs.read(self.bundle / "manifest.json")
        if manifest["runtime"] != environment():
            raise ValueError("Use the project's frozen ML Python environment")
        for name, expected in manifest["source_sha256"].items():
            if inputs.file_hash(REPO / name) != expected:
                raise ValueError("Frozen inference source changed: " + name)
        self.trace = inputs.read(trace)
        self.cpu = inputs.read(cpu)
        inputs.verify_bindings(self.trace["inputs_sha256"])
        inputs.verify_bindings(self.cpu["inputs_sha256"])
        self.services = sorted(row["service"] for row in manifest["services"])
        # Only this verified, locally pinned artifact is deserialized.
        loaded = joblib.load(self.bundle / "models.joblib")
        self.models = {s: loaded[s, c["method"]] for s in self.services}
        for service, model in self.models.items():
            declared = next(r for r in manifest["services"] if r["service"] == service)
            declared = next(r for r in declared["models"] if r["method"] == c["method"])
            if tuple(model.names) != FEATURES or model.threshold != declared["threshold"] or model.method != c["method"]:
                raise ValueError("Serialized detector does not match the pinned contract")
        self.identities = {"model": c["model_manifest_sha256"], "application_policy": c["trace_policy_sha256"],
                           "cpu_calibration": c["cpu_calibration_sha256"], "fusion": c["fusion_sha256"],
                           "deployment": inputs.file_hash(CONTRACT),
                           "implementation": digest({n: inputs.file_hash(REPO / "ml_api" / n)
                                                     for n in ("inference.py", "server.py")})}

    def model_info(self):
        return {"schema": "bank-ml-model-info/1.0", "scope": "development", "method": self.contract["method"],
                "identities": self.identities, "services": self.services, "features": list(FEATURES),
                "window_seconds": 10, "history_seconds": 60, "cpu_context_reset_seconds": 60,
                "live_ingestion": False, "trained_during_request": False,
                "operating_scope": "Fixed development policies; cross-condition generalization remains incomplete"}

    def analyze(self, request):
        request = object_fields(request, ("schema", "reference_start_unix_ns", "capture_start_unix_ns", "window_index", "services"), "request")
        if request.get("schema") != REQUEST_SCHEMA:
            raise RequestError("Unsupported request schema")
        reference = timestamp(request.get("reference_start_unix_ns"), "reference_start_unix_ns")
        capture = timestamp(request.get("capture_start_unix_ns"), "capture_start_unix_ns")
        wi = request.get("window_index")
        if type(wi) is not int or not 0 <= wi <= 1_000_000 or capture > reference:
            raise RequestError("Invalid window index or capture start")
        start, asof = reference + wi * 10 * NS, reference + (wi + 1) * 10 * NS
        rows = request.get("services")
        if type(rows) is not list or len(rows) > len(self.services):
            raise RequestError("services must be a list of up to five unique services")
        observed, details, cpu_rows = {}, [], []
        for row in rows:
            row = object_fields(row, ("service", "features", "quality", "trace_p95_seconds", "trace_p95_last_unix_ns", "cpu"), "service")
            service = row.get("service")
            if type(service) is not str or service not in self.services or service in observed:
                raise RequestError("Unknown or duplicate service")
            observed[service] = row
        for service in self.services:
            row = observed.get(service, {})
            features = object_fields(row.get("features", {}), FEATURES, "features")
            values = {n: number(features.get(n), n, 1 if n == "trace_error_fraction" else None) for n in FEATURES}
            q = quality(row.get("quality", {}), asof)
            ready = capture <= start - 60 * NS
            issues = []
            if not ready:
                issues.append("history_not_ready")
            if any(v is None for v in values.values()):
                issues.append("incomplete_features")
            if len(q["instances"]) > 1 or any(q["issues"].get(n, 0) for n in STRUCTURAL_ISSUES):
                issues.append("structural_quality_violation")
            count = q["counts"].get("trace_latency_p50_seconds", 0)
            if not count or q["counts"].get("trace_error_fraction", 0) != count:
                issues.append("incomplete_trace_status")
            for name in FEATURES:
                key = "trace" if name == "trace_latency_p50_seconds" else name
                last = q["last"].get(key)
                if values[name] is not None and last is None:
                    issues.append("feature_time_unavailable")
                if last is not None and name.startswith("history_") and last > start:
                    raise RequestError("Historical feature uses the current window")
            for name in ("history_cpu_cores", "history_trace_latency_p50_seconds"):
                if values[name] is not None and q["counts"].get(name) != 6:
                    issues.append("incomplete_history")
            eligible = not issues
            prediction = self.models[service].predict_one(values, eligible)
            p95 = number(row.get("trace_p95_seconds"), "trace_p95_seconds")
            p95_last = timestamp(row.get("trace_p95_last_unix_ns"), "trace_p95_last_unix_ns", optional=True)
            if p95_last is not None and p95_last > asof:
                raise RequestError("Future p95 observation")
            p95_valid = p95 is not None and p95_last is not None and start < p95_last <= asof
            if p95_valid and q["counts"].get("trace_latency_p95_seconds", 0) < 5:
                raise RequestError("p95 has fewer than five observations")
            window = {"quality": q, "asof_unix_ns": asof,
                      "maximum_used_unix_ns": max((v for v in q["last"].values() if v is not None), default=None)}
            error_valid, error_reason = guard_eligibility(window, values, "trace_error_fraction")
            high_latency = p95 > self.trace["latency_limits"][service]["threshold_seconds"] if p95_valid else None
            high_error = values["trace_error_fraction"] > self.trace["error_limits"][service]["threshold"] if error_valid else None
            application = combine_decisions([high_latency, high_error])
            cpu = self._cpu(row.get("cpu", {}), wi, start, asof, service)
            cpu_rows.append({"service": service, "alarm": cpu["alarm"], "throttled_seconds_per_second": cpu["rate"]})
            details.append({"service": service, "ml": prediction,
                "application": {"alarm": application, "p95_alarm": high_latency, "error_alarm": high_error,
                                "p95_seconds": p95, "error_fraction": values["trace_error_fraction"],
                                "error_unavailable_reason": error_reason},
                "cpu": cpu, "quality": {"history_ready": ready, "ml_eligible": eligible, "ml_unavailable_reasons": sorted(set(issues))}})
        fused = fuse_window(ml_alarm=system(r["ml"]["alarm"] for r in details),
                            application_alarm=system(r["application"]["alarm"] for r in details),
                            cpu_rows=cpu_rows, expected_services=self.services)
        return {"schema": RESPONSE_SCHEMA, "scope": "development", "identities": self.identities,
                "window_index": wi, "window_start_unix_ns": str(start), "asof_unix_ns": str(asof),
                "asof_utc": datetime.fromtimestamp(asof / NS, timezone.utc).isoformat(),
                "services": details, "evidence": fused,
                "coverage": {"expected_services": len(self.services), "received_services": len(rows),
                             "ml_decided_services": sum(r["ml"]["alarm"] is not None for r in details),
                             "cpu_decided_services": sum(r["cpu"]["alarm"] is not None for r in details)},
                "live_ingestion": False}

    def _cpu(self, value, wi, start, asof, service):
        value = object_fields(value, ("rate", "previous_rate", "previous_asof_unix_ns", "generation", "previous_generation"), "cpu")
        current = number(value.get("rate"), "cpu.rate")
        previous = number(value.get("previous_rate"), "cpu.previous_rate")
        last = timestamp(value.get("previous_asof_unix_ns"), "cpu.previous_asof_unix_ns", optional=True)
        if last is not None and last > start:
            raise RequestError("Previous CPU window is in the future")
        for key in ("generation", "previous_generation"):
            identity = value.get(key)
            if identity is not None and (type(identity) is not str or not 1 <= len(identity) <= 128):
                raise RequestError("Invalid CPU generation identity")
        reasons = []
        if current is not None and value.get("generation") is None:
            current = None
            reasons.append("current_generation_unknown")
        if wi in (0, 6):
            previous = None
            reasons.append("fixed_context_reset")
        elif last != start:
            previous = None
            reasons.append("previous_window_unavailable_or_gap")
        elif value.get("generation") is None or value.get("previous_generation") != value.get("generation"):
            previous = None
            reasons.append("previous_generation_unavailable_or_changed")
        score = min(previous, current) if previous is not None and current is not None else None
        if previous == 0 or current == 0:
            score = 0.0
        context = "first_minute" if wi < 6 else "after_first_minute"
        threshold = self.cpu["thresholds"][service][context]["threshold_seconds_per_second"]
        return {"rate": current, "persistent_score": score, "threshold": threshold, "context": context,
                "alarm": score > threshold if score is not None else None, "availability_notes": reasons}
