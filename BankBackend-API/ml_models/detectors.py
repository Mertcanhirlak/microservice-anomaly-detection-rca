"""Train-only preprocessing and validation-only thresholds."""
import numpy as np
from sklearn.ensemble import IsolationForest


def finite_matrix(values, width):
    values = np.asarray(values, dtype=np.float64)
    if values.ndim != 2 or values.shape[1] != width or not np.isfinite(values).all():
        raise ValueError("Expected the finite numeric feature allowlist")
    return values


class ServiceDetector:
    def __init__(self, method, names, policy):
        if method not in {"robust_deviation", "isolation_forest"}:
            raise ValueError("Unknown method")
        self.method, self.names, self.policy = method, list(names), policy

    def fit(self, train):
        train = finite_matrix(train, len(self.names))
        if len(train) < self.policy["minimum_train_rows"]:
            raise ValueError("Too few training rows")
        self.center = np.median(train, axis=0)
        mad = np.median(np.abs(train-self.center), axis=0)
        iqr = np.quantile(train, .75, axis=0)-np.quantile(train, .25, axis=0)
        floor = np.array([self.policy["scale_floors"][name] for name in self.names])
        if np.any(floor <= 0):
            raise ValueError("Physical scale floors must be positive")
        self.scale = np.maximum.reduce([1.4826*mad, iqr/1.349, floor])
        self.variable = np.ptp(train, axis=0) > 0
        if self.method == "isolation_forest":
            if not self.variable.any():
                raise ValueError("No variable training features for Isolation Forest")
            self.forest = IsolationForest(random_state=self.policy["seed"], **self.policy["isolation_forest"])
            self.forest.fit(((train-self.center)/self.scale)[:, self.variable])
        self.train_rows = len(train)
        return self

    def score(self, values):
        values = finite_matrix(values, len(self.names))
        if not len(values):
            return np.empty(0)
        scaled = (values-self.center)/self.scale
        result = np.max(np.abs(scaled), axis=1) if self.method == "robust_deviation" else -self.forest.score_samples(scaled[:, self.variable])
        if not np.isfinite(result).all():
            raise ValueError("Non-finite anomaly score")
        return result

    def calibrate(self, validation):
        scores = self.score(validation)
        if len(scores) < self.policy["minimum_validation_rows"]:
            raise ValueError("Too few independent-partition validation rows")
        self.validation_scores = np.sort(scores)
        self.threshold = float(scores.max())
        return self

    def decisions(self, values):
        scores = self.score(values)
        # Left insertion includes all tied calibration observations in the tail.
        tails = (1+len(self.validation_scores)-np.searchsorted(self.validation_scores, scores, side="left"))/(len(self.validation_scores)+1)
        return scores, scores > self.threshold, tails

    def metadata(self):
        return {"method": self.method, "feature_names": self.names, "center": self.center.tolist(),
            "scale": self.scale.tolist(), "training_constant_features": [name for name, variable in zip(self.names, self.variable) if not variable],
            "used_features": self.names if self.method == "robust_deviation" else [name for name, variable in zip(self.names, self.variable) if variable],
            "train_rows": self.train_rows, "validation_rows": len(self.validation_scores),
            "validation_scores": self.validation_scores.tolist(), "threshold": self.threshold,
            "effective_max_samples": self.forest.max_samples_ if self.method == "isolation_forest" else None}
