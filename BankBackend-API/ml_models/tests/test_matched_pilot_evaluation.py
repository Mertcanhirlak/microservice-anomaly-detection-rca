from contextlib import ExitStack
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import joblib
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from experiments.protocol import atomic_json
from experiments.tests.test_protocol import unit_directory
from ml_models import matched_pilot_evaluation as evaluation
from ml_models import two_day_study as frozen
from ml_models.tests.test_v2 import window, values
from ml_models.v2_detectors import METHODS, V2ServiceDetector


def synthetic(services=("svc",)):
    predictions, labels = [], []
    for session in range(6):
        healthy = session % 2 == 0
        for service in services:
            for n in range(12):
                key = {"session_id": f"bank:s{session}", "service": service, "window_index": n,
                    "asof_unix_ns": (n+1)*10_000_000_000, "window_start_unix_ns": n*10_000_000_000}
                labels.append({**key, "partition": "development_only", "healthy_control": healthy,
                    "root_service": None if healthy else "svc", "fault_type": None if healthy else "delay",
                    "inject_start_unix_ns": None if healthy else 30_000_000_000,
                    "inject_end_unix_ns": None if healthy else 60_000_000_000})
                for method in METHODS:
                    predictions.append({**key, "method": method, "alarm": not healthy and n in (3, 4, 5)})
    return predictions, labels


class PilotSummaryTests(unittest.TestCase):
    def test_phases_and_all_three_faults_are_preserved_without_candidate_selection(self):
        p, labels = synthetic()
        result = evaluation.summarize_pilot(p, labels, ["svc"])
        for method in result["methods"]:
            self.assertEqual((45, 9, 18, 9, 0, 3), tuple(method[k] for k in
                ("negative_windows", "positive_windows", "excluded_recovery_or_unknown", "true_positive", "false_positive", "clean_event_detection_count")))
        self.assertFalse(result["final_blind_test"])
        self.assertIn("none", result["candidate_selection"])

    def test_positive_unknown_and_prefix_alarm_are_not_hidden(self):
        p, labels = synthetic()
        for row in p:
            if row["session_id"] == "bank:s1" and row["window_index"] == 3:
                row["alarm"] = None
            if row["session_id"] == "bank:s3" and row["window_index"] == 0:
                row["alarm"] = True
        result = evaluation.summarize_pilot(p, labels, ["svc"])
        for method in result["methods"]:
            self.assertEqual((8, 1, 1, 2), tuple(method[k] for k in ("true_positive", "abstained_positive", "false_positive", "clean_event_detection_count")))
            self.assertEqual(8/9, method["positive_decision_coverage"])

    def test_duplicate_predictions_and_incomplete_service_inventory_are_rejected(self):
        p, labels = synthetic(("a", "b"))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            evaluation.summarize_pilot(p + [p[0]], labels, ["a", "b"])
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            evaluation.summarize_pilot(p[:-1], labels, ["a", "b"])

    def test_real_scoring_writes_all_predictions_before_first_label_read(self):
        with unit_directory() as directory, ExitStack() as patches:
            root = Path(directory)
            pilot = root / "studies/pilot"
            dataset = root / "data/pilot"
            features = dataset / "features"
            features.mkdir(parents=True)
            services = ["a", "b", "c", "d", "e"]
            predictions, labels = synthetic(services)
            x, base, names = values()
            base["isolation_forest"]["n_estimators"] = 8
            x[:, 0] += np.linspace(0, .001, len(x))
            models = {}
            for method in METHODS:
                detector = V2ServiceDetector(method, names, base).fit(x).calibrate(x[:10],
                    {"current_latency_upper": x[:10, 3], "current_error_upper": x[:10, 4]} if method == "hybrid_if_guards" else None)
                for service in services:
                    models[(service, method)] = detector
            bundle = root / "bundle"
            bundle.mkdir()
            joblib.dump(models, bundle / "models.joblib")
            atomic_json(bundle / "manifest.json", {"status": "fixture"})
            rows, windows = [], []
            for label in labels:
                w = window(label["session_id"], "development_only", label["window_index"])
                w.update({k: label[k] for k in ("service", "asof_unix_ns", "window_start_unix_ns")})
                row = {k: w[k] for k in frozen.inputs.KEYS}
                row.update(dict(zip(names, x[0])))
                rows.append(row)
                windows.append(w)
            pq.write_table(pa.Table.from_pylist(windows), features / "windows.parquet")
            pq.write_table(pa.Table.from_pylist(rows), features / "bank-matrix.parquet")
            atomic_json(features / "manifest.json", {"policy": {"bank_services": services}})
            (features / "evaluation-labels.jsonl").write_text("".join(json.dumps(r)+"\n" for r in labels), encoding="utf-8")
            state = {"sessions": []}
            for n in range(6):
                capture = root / "runs" / str(n)
                atomic_json(capture / "manifest.json", {"run_id": f"s{n}"})
                state["sessions"].append({"run_path": str(capture)})
            atomic_json(pilot / "pilot.json", {"source": {"fingerprint": "same"}, "frozen_model": {}})
            atomic_json(pilot / "collection.json", state)
            atomic_json(dataset / "processing.json", {"source": {"fingerprint": "same"}, "selected_runs": [r["run_path"] for r in state["sessions"]]})
            patches.enter_context(patch.object(evaluation.pilot, "pilot_path", side_effect=lambda p: Path(p)))
            patches.enter_context(patch.object(evaluation.pilot, "OUTPUTS", root / "data"))
            patches.enter_context(patch.object(evaluation.pilot, "BUNDLE", bundle))
            patches.enter_context(patch.object(evaluation.pilot, "model_binding", return_value={}))
            patches.enter_context(patch.object(evaluation.pilot, "verify_collection", return_value={"ready_for_processing": True}))
            patches.enter_context(patch.object(evaluation, "verify_processed", return_value={"passed": True}))
            patches.enter_context(patch.object(frozen, "MODELS", root / "models"))
            patches.enter_context(patch.object(frozen, "verify_bundle", return_value={"passed": True}))
            patches.enter_context(patch.object(frozen, "protect_history", return_value={}))
            patches.enter_context(patch.object(evaluation.shared, "LOCK", root / "control/experiment.lock"))
            patches.enter_context(patch.object(evaluation.shared, "BATCH_LOCK", root / "control/batch.lock"))
            output = root / "models/evaluation"
            original = Path.read_text
            def labels_after_predictions(path, *args, **kwargs):
                if path.name == "evaluation-labels.jsonl":
                    self.assertTrue((output / "predictions.jsonl").exists())
                    self.assertEqual(1440, len((output / "predictions.jsonl").read_text(encoding="utf-8").splitlines()))
                return original(path, *args, **kwargs)
            with patch.object(Path, "read_text", labels_after_predictions):
                self.assertEqual(1440, evaluation.evaluate(pilot, output)["predictions"])
            self.assertFalse(evaluation.shared.BATCH_LOCK.exists())


if __name__ == "__main__":
    unittest.main()
