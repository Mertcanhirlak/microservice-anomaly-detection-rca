import copy
import json
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import joblib
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from experiments.protocol import atomic_json
from experiments.tests.test_protocol import unit_directory
from ml_models import v2_evaluation as evaluation
from ml_models import v2_training as training
from ml_models.v2_detectors import METHODS, V2ServiceDetector


def policy():
    return json.loads(training.SPEC.read_text(encoding="utf-8"))


def candidate(method, **overrides):
    return {"method": method, "false_alarm_fraction_among_decided_negative": 0.,
        "negative_decision_coverage": 1., "positive_decision_coverage": 1.,
        "clean_event_detection_count": 4, "macro_positive_alarm_fraction": 1., **overrides}


class SelectionTests(unittest.TestCase):
    def test_exact_boundaries_qualify_but_unknowns_and_excess_false_alarms_do_not(self):
        rows = [candidate("directional_robust", false_alarm_fraction_among_decided_negative=.05,
            negative_decision_coverage=.90, positive_decision_coverage=.90)]
        self.assertEqual("directional_robust", evaluation.select_candidate(rows, policy())["selected_method"])
        for change in ({"false_alarm_fraction_among_decided_negative": .05001},
                {"negative_decision_coverage": .8999}, {"positive_decision_coverage": .8999},
                {"false_alarm_fraction_among_decided_negative": None}):
            with self.subTest(change=change):
                rows = [candidate("directional_robust", **change)]
                self.assertEqual("no_qualifying_candidate", evaluation.select_candidate(rows, policy())["status"])

    def test_registered_ranking_and_directional_exact_tie_preference(self):
        rows = [candidate("hybrid_if_guards"), candidate("directional_robust"), candidate("reference_if")]
        selection = evaluation.select_candidate(rows, policy())
        self.assertEqual(["directional_robust", "hybrid_if_guards"], selection["qualifying_methods_in_order"])
        rows[0]["clean_event_detection_count"] = 3
        rows[1]["macro_positive_alarm_fraction"] = .8
        self.assertEqual("directional_robust", evaluation.select_candidate(rows, policy())["selected_method"])
        rows[0]["clean_event_detection_count"] = 4
        self.assertEqual("hybrid_if_guards", evaluation.select_candidate(rows, policy())["selected_method"])

    def test_a_silent_mostly_unknown_model_cannot_win(self):
        rows = [candidate("hybrid_if_guards", false_alarm_fraction_among_decided_negative=0.,
            negative_decision_coverage=.1, positive_decision_coverage=0., clean_event_detection_count=0,
            macro_positive_alarm_fraction=0.)]
        selection = evaluation.select_candidate(rows, policy())
        self.assertIsNone(selection["selected_method"])
        self.assertEqual(2, len(rows[0]["engineering_target_failures"]))


class DevelopmentTests(unittest.TestCase):
    def fixture(self, root, prefix_alarm=False):
        spec = policy()
        dataset = root / "collection"
        features = dataset / "features"
        features.mkdir(parents=True)
        names = spec["features"]["allowlist"]
        train = np.tile([.01, 100.*1024**2, 4., .05, 0., .01, .05], (40, 1))
        train[:, 0] += np.linspace(0, .001, len(train))
        guards = {"current_latency_upper": train[:10, 3], "current_error_upper": train[:10, 4]}
        models = {("svc", method): V2ServiceDetector(method, names, spec).fit(train).calibrate(
            train[:10], guards if method == "hybrid_if_guards" else None) for method in METHODS}
        bundle = root / "models/bundle"
        bundle.mkdir(parents=True)
        frozen = {"feature_names": names, "input_bindings_sha256": {}, "services": [
            {"service": "svc", "models": [models[("svc", m)].metadata() for m in METHODS]}]}
        atomic_json(bundle / "manifest.json", frozen)
        atomic_json(bundle / "protocol.json", spec)
        joblib.dump(models, bundle / "models.joblib")
        ordinals = sorted(spec["input"]["development_control_ordinals"]+spec["input"]["development_fault_ordinals"])
        faults = set(spec["input"]["development_fault_ordinals"])
        windows, vectors, labels, sessions, metadata = [], [], [], {}, {}
        for ordinal in ordinals:
            sid, start = "bank:dev-"+str(ordinal), ordinal*1000*10**9
            sessions[sid] = {"ordinal": ordinal, "role": "development_only"}
            metadata[sid] = {"start_unix_ns": start, "end_unix_ns": start+30*10**9}
            for n in range(3):
                end = start+(n+1)*10*10**9
                partial = ordinal == 14 and n == 1
                w = {"session_id": sid, "service": "svc", "window_index": n, "asof_unix_ns": end,
                    "window_start_unix_ns": end-10*10**9, "source": "bank", "partition": "development_only",
                    "maximum_used_unix_ns": end-1, "eligible_for_bank_scoring": not partial,
                    "quality_json": json.dumps({"instances": ["one"], "issues": {},
                        "counts": {"trace_latency_p50_seconds": 3, "trace_error_fraction": 3},
                        "last": {"trace": end-1, "trace_error_fraction": end-1}})}
                values = train[0].copy().tolist()
                if ordinal in faults and n == 1 or prefix_alarm and ordinal == 3 and n == 0:
                    values[3] = .2
                if partial:
                    values[6] = None
                vector = {k: w[k] for k in training.KEYS}
                vector.update(dict(zip(names, values)))
                windows.append(w)
                vectors.append(vector)
                labels.append({**{k: w[k] for k in training.KEYS}, "partition": "development_only",
                    "healthy_control": ordinal not in faults, "root_service": "svc" if ordinal in faults else None,
                    "fault_type": "delay" if ordinal in faults else None,
                    "inject_start_unix_ns": start+10*10**9 if ordinal in faults else None,
                    "inject_end_unix_ns": start+20*10**9 if ordinal in faults else None})
        pq.write_table(pa.Table.from_pylist(windows), features / "windows.parquet")
        pq.write_table(pa.Table.from_pylist(vectors), features / "bank-matrix.parquet")
        label_file = features / "evaluation-labels.jsonl"
        label_file.write_text("".join(json.dumps(r)+"\n" for r in labels), encoding="utf-8")
        context = {"spec": spec, "dataset": dataset, "features": {"policy": {"bank_services": ["svc"]}},
            "development_sessions": sessions, "development_metadata": metadata}
        return context, frozen, bundle, label_file

    def patches(self, stack, root, context, frozen):
        stack.enter_context(patch.object(training, "MODELS", root / "models"))
        stack.enter_context(patch.object(evaluation, "LOCK", root / "control/experiment.lock"))
        stack.enter_context(patch.object(evaluation, "BATCH_LOCK", root / "control/fault-study.lock"))
        stack.enter_context(patch.object(evaluation, "admit_evaluation", return_value=(context, frozen)))
        stack.enter_context(patch.object(evaluation, "verify_v2", return_value={"passed": True}))
        stack.enter_context(patch.object(evaluation, "protected_v1", return_value={}))
        stack.enter_context(patch("builtins.print"))

    def test_predictions_are_sealed_before_labels_and_inference_never_fits_or_calibrates(self):
        with unit_directory() as directory, ExitStack() as stack:
            root = Path(directory)
            context, frozen, bundle, label_file = self.fixture(root)
            self.patches(stack, root, context, frozen)
            output = root / "models/evaluation"
            original_read = Path.read_text
            label_calls = []
            def checked_read(path, *args, **kwargs):
                if path == label_file:
                    self.assertTrue((output / "predictions-seal.json").is_file())
                    label_calls.append(1)
                return original_read(path, *args, **kwargs)
            before = evaluation.model_inventory(bundle)
            with patch.object(Path, "read_text", checked_read), patch.object(V2ServiceDetector, "fit", side_effect=AssertionError("Refit")), patch.object(V2ServiceDetector, "calibrate", side_effect=AssertionError("Recalibration")):
                checked = evaluation.evaluate_v2(bundle, output)
            self.assertEqual([1], label_calls)
            self.assertEqual(96, checked["prediction_rows"])
            self.assertEqual(before, evaluation.model_inventory(bundle))
            summary = evaluation.read(output / "evaluation.json")
            hybrid = next(m for m in summary["methods"] if m["method"] == "hybrid_if_guards")
            directional = next(m for m in summary["methods"] if m["method"] == "directional_robust")
            self.assertEqual((4, 4, 0), (hybrid["true_positive"], hybrid["positive_windows"], hybrid["abstained_positive"]))
            self.assertEqual((3, 4, 1), (directional["true_positive"], directional["positive_windows"], directional["abstained_positive"]))
            self.assertEqual(.75, directional["positive_alarm_fraction_including_abstentions"])
            self.assertEqual("hybrid_if_guards", checked["selection"]["selected_method"])
            with patch.object(evaluation.joblib, "load", side_effect=AssertionError("Deserialize in verification")):
                self.assertTrue(evaluation.verify_evaluation_v2(output)["passed"])
            with self.assertRaisesRegex(ValueError, "new separate"):
                evaluation.evaluate_v2(bundle, output)

    def test_changing_labels_changes_metrics_but_never_predictions_or_models(self):
        with unit_directory() as directory, ExitStack() as stack:
            root = Path(directory)
            context, frozen, bundle, label_file = self.fixture(root)
            self.patches(stack, root, context, frozen)
            first, second = root / "models/a", root / "models/b"
            evaluation.evaluate_v2(bundle, first)
            labels = [json.loads(line) for line in label_file.read_text().splitlines()]
            for row in labels:
                if not row["healthy_control"]:
                    row["inject_start_unix_ns"] -= 5*10**9
            label_file.write_text("".join(json.dumps(r)+"\n" for r in labels))
            evaluation.evaluate_v2(bundle, second)
            self.assertEqual(evaluation.file_hash(first / "predictions.json"), evaluation.file_hash(second / "predictions.json"))
            self.assertNotEqual(evaluation.file_hash(first / "evaluation.json"), evaluation.file_hash(second / "evaluation.json"))

    def test_prefix_alarm_removes_clean_event_credit_and_can_make_all_candidates_fail(self):
        with unit_directory() as directory, ExitStack() as stack:
            root = Path(directory)
            context, frozen, bundle, _ = self.fixture(root, prefix_alarm=True)
            self.patches(stack, root, context, frozen)
            output = root / "models/evaluation"
            checked = evaluation.evaluate_v2(bundle, output)
            hybrid = next(m for m in evaluation.read(output / "evaluation.json")["methods"] if m["method"] == "hybrid_if_guards")
            self.assertEqual((3, 4, 1), (hybrid["clean_event_detection_count"], hybrid["fault_sessions_with_any_positive_alarm"], hybrid["fault_sessions_with_prefix_alarm"]))
            self.assertEqual("no_qualifying_candidate", checked["selection"]["status"])

    def test_corrupt_bundle_is_rejected_before_deserialization_and_output_creation(self):
        with unit_directory() as directory, ExitStack() as stack:
            root = Path(directory)
            stack.enter_context(patch.object(training, "MODELS", root / "models"))
            stack.enter_context(patch.object(evaluation, "LOCK", root / "control/experiment.lock"))
            stack.enter_context(patch.object(evaluation, "BATCH_LOCK", root / "control/fault-study.lock"))
            stack.enter_context(patch.object(evaluation, "verify_v2", side_effect=ValueError("Model checksum mismatch")))
            output = root / "models/eval"
            with patch.object(evaluation.joblib, "load", side_effect=AssertionError("Unsafe load")):
                with self.assertRaisesRegex(ValueError, "checksum"):
                    evaluation.evaluate_v2(root / "models/bundle", output)
            self.assertFalse(output.exists())
            self.assertFalse(evaluation.BATCH_LOCK.exists())

    def test_missing_service_windows_or_duplicate_numeric_keys_are_not_silently_dropped(self):
        with unit_directory() as directory:
            context, _, _, _ = self.fixture(Path(directory))
            path = context["dataset"] / "features/bank-matrix.parquet"
            rows = pq.read_table(path).to_pylist()
            pq.write_table(pa.Table.from_pylist(rows+[rows[0]]), path)
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                evaluation.load_development(context)
            pq.write_table(pa.Table.from_pylist(rows[:-1]), path)
            with self.assertRaisesRegex(ValueError, "mismatch"):
                evaluation.load_development(context)

    def test_live_evaluation_lock_is_preserved(self):
        with unit_directory() as directory, ExitStack() as stack:
            root = Path(directory)
            stack.enter_context(patch.object(training, "MODELS", root / "models"))
            stack.enter_context(patch.object(evaluation, "LOCK", root / "control/experiment.lock"))
            stack.enter_context(patch.object(evaluation, "BATCH_LOCK", root / "control/fault-study.lock"))
            output = root / "models/eval"
            owner = {"kind": "v2-development-evaluation", "pid": 123, "output_path": str(output)}
            atomic_json(evaluation.BATCH_LOCK, owner)
            with patch.object(evaluation, "process_alive", return_value=True), self.assertRaisesRegex(ValueError, "alive"):
                evaluation.recover_evaluation(output)
            self.assertEqual(owner, evaluation.read(evaluation.BATCH_LOCK))


if __name__ == "__main__":
    unittest.main()
