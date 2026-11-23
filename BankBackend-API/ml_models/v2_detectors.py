"""The four registered V2 development methods; no changes to frozen V1 code."""
import numpy as np

from ml_models.detectors import ServiceDetector, finite_matrix

METHODS = ("reference_robust", "reference_if", "directional_robust", "hybrid_if_guards")
STRUCTURAL_ISSUES = {"observation_gap", "counter_reset", "non_increasing_time", "unit_mismatch",
    "unsupported_counter_semantics", "mixed_counter_generations"}


def backbone_policy(spec):
    return {"seed": spec["isolation_forest"]["random_state"],
        "minimum_train_rows": spec["features"]["minimum_fit_rows_per_service"],
        "minimum_validation_rows": spec["features"]["minimum_calibration_rows_per_service_or_head"],
        "scale_floors": spec["preprocessing"]["scale_floors"],
        "isolation_forest": {k: spec["isolation_forest"][k] for k in
            ("n_estimators", "max_samples", "contamination", "max_features", "bootstrap", "n_jobs")}}


def combine_decisions(decisions):
    if any(value is True for value in decisions):
        return True
    return False if decisions and all(value is False for value in decisions) else None


def guard_eligibility(window, values, feature):
    """Current trace observations can be valid when historical latency is missing."""
    value = values.get(feature)
    if value is None or not np.isfinite(value):
        return False, "current_feature_unavailable"
    if window["maximum_used_unix_ns"] is not None and window["maximum_used_unix_ns"] > window["asof_unix_ns"]:
        return False, "future_observation"
    quality = window["quality"]
    if len(quality["instances"]) > 1 or any(quality["issues"].get(n, 0) for n in STRUCTURAL_ISSUES):
        return False, "structural_quality_violation"
    count = quality["counts"].get("trace_latency_p50_seconds", 0)
    if count <= 0 or quality["counts"].get("trace_error_fraction", 0) != count:
        return False, "trace_status_or_instrumentation_coverage"
    last = quality["last"].get("trace" if feature == "trace_latency_p50_seconds" else "trace_error_fraction")
    if type(last) is not int or last > window["asof_unix_ns"]:
        return False, "trace_time_unavailable_or_future"
    return True, None


class V2ServiceDetector:
    def __init__(self, method, names, spec):
        if method not in METHODS or list(names) != spec["features"]["allowlist"]:
            raise ValueError("Unknown V2 method or feature order")
        self.method, self.names, self.spec = method, list(names), spec
        self.definition = next(row for row in spec["methods"] if row["id"] == method)
        kind = "isolation_forest" if method in {"reference_if", "hybrid_if_guards"} else "robust_deviation"
        self.base = ServiceDetector(kind, names, backbone_policy(spec))

    def fit(self, train):
        self.base.fit(train)
        return self

    def score_complete(self, values):
        values = finite_matrix(values, len(self.names))
        if not len(values):
            return np.empty(0)
        if self.method != "directional_robust":
            return self.base.score(values)
        scaled = (values-self.base.center)/self.base.scale
        contributions = []
        for index, name in enumerate(self.names):
            direction = self.definition["directions"][name]
            if direction not in {"absolute", "positive_part"}:
                raise ValueError("Unknown direction")
            contributions.append(np.abs(scaled[:, index]) if direction == "absolute" else np.maximum(0, scaled[:, index]))
        return np.max(np.column_stack(contributions), axis=1)

    def guard_scores(self, head, values):
        values = np.asarray(values, dtype=float)
        if values.ndim != 1 or not np.isfinite(values).all():
            raise ValueError("A guard needs finite observed one-dimensional values")
        feature = self.definition["guard_features"][head]
        index = self.names.index(feature)
        return np.maximum(0, (values-self.base.center[index])/self.base.scale[index])

    def calibrate(self, validation, guard_validation=None):
        scores = self.score_complete(validation)
        minimum = self.spec["features"]["minimum_calibration_rows_per_service_or_head"]
        if len(scores) < minimum:
            raise ValueError("Too few full-vector validation rows")
        validation_scores, threshold = np.sort(scores), float(scores.max())
        guards = {}
        if self.method == "hybrid_if_guards":
            if guard_validation is None or set(guard_validation) != set(self.definition["guard_features"]):
                raise ValueError("Both registered guard calibration selections are required")
            for head, feature in self.definition["guard_features"].items():
                observed = np.asarray(guard_validation[head], dtype=float)
                scores = self.guard_scores(head, observed)
                if len(scores) < minimum:
                    raise ValueError("Too few guard validation observations")
                index = self.names.index(feature)
                guards[head] = {"feature": feature, "center": float(self.base.center[index]),
                    "scale": float(self.base.scale[index]), "threshold": float(scores.max()),
                    "validation_rows": len(scores), "validation_scores": np.sort(scores).tolist()}
        # Publish calibration only once all required selections have passed.
        self.validation_scores, self.threshold, self.guards = validation_scores, threshold, guards
        self.base.validation_scores, self.base.threshold = validation_scores, threshold
        self.calibrated = True
        return self

    def predict_one(self, values, complete_eligible, guard_valid=None):
        """Keep unobserved heads unknown; no aggregate score for the hybrid."""
        if not getattr(self, "calibrated", False):
            raise ValueError("Calibrate all heads before inference")
        primary = "reference_if" if self.method == "hybrid_if_guards" else self.method
        score = float(self.score_complete([[values.get(n) for n in self.names]])[0]) if complete_eligible else None
        heads = {primary: {"score": score, "threshold": self.threshold,
            "alarm": bool(score > self.threshold) if score is not None else None}}
        if self.method == "hybrid_if_guards":
            if guard_valid is None or set(guard_valid) != set(self.guards):
                raise ValueError("Explicit availability is required for every guard")
            for head, detail in self.guards.items():
                score = float(self.guard_scores(head, [values.get(detail["feature"])])[0]) if guard_valid[head] else None
                heads[head] = {"score": score, "threshold": detail["threshold"],
                    "alarm": bool(score > detail["threshold"]) if score is not None else None}
        alarm = combine_decisions([row["alarm"] for row in heads.values()])
        return {"method": self.method, "alarm": alarm, "heads": heads,
            "triggered_heads": [name for name, row in heads.items() if row["alarm"] is True],
            "unavailable_heads": [name for name, row in heads.items() if row["alarm"] is None],
            "abstention_reason": "required_head_unavailable" if alarm is None else None}

    def metadata(self):
        return {**self.base.metadata(), "method": self.method, "role": self.definition["role"],
            "score_definition": self.definition.get("score", "Separate IF and upper-deviation heads; no aggregate numeric score"),
            "directions": self.definition.get("directions"), "guards": self.guards,
            "required_heads": self.definition.get("heads", [self.method]),
            "threshold_source": "healthy validation only", "parameters_source": "identical complete healthy training keys"}
