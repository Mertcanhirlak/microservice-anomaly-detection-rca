import copy
from contextlib import ExitStack
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from experiments.protocol import atomic_json
from experiments.tests.test_protocol import unit_directory
from ml_models import two_day_inputs as data
from ml_models import two_day_study as study
from ml_models.v2_detectors import METHODS, V2ServiceDetector, guard_eligibility
from ml_models.tests.test_v2 import window


def fixture(root, trees=8):
    root = Path(root)
    dataset = root / "input"
    dataset.mkdir()
    base, protocol = study.read(study.BASE_SPEC), study.read(study.SPEC)
    base["isolation_forest"]["n_estimators"] = trees
    names = base["features"]["allowlist"]
    windows, matrix, roster = [], [], []
    for day in (1, 2):
        for role, count in (("train", 40), ("validation", 10)):
            sid = f"day{day}-{role}"
            roster.append({"session_id": sid, "day": day, "partition": role,
                "traffic": "4", "mix": "balanced", "condition": "fresh", "split_group": sid})
            for n in range(count):
                w = window(sid, role, n)
                w["window_start_unix_ns"] = w["asof_unix_ns"] - 100
                row = {k: w[k] for k in data.KEYS}
                row.update(dict(zip(names, [.01 + n*.0001 + day*.00001, 100.*1024**2, 4., .05, 0., .01, .05])))
                windows.append(w)
                matrix.append(row)
    pq.write_table(pa.Table.from_pylist(windows), dataset / "windows.parquet")
    pq.write_table(pa.Table.from_pylist(matrix), dataset / "bank-matrix.parquet")
    atomic_json(dataset / "manifest.json", {"status": "fixture"})
    atomic_json(dataset / "selection.json", {"sessions": roster})
    reg = {"schema": "bank-two-day-registration/1.0", "status": "registered", "input_path": str(dataset),
        "revision": protocol["revision"], "input_manifest_sha256": study.file_hash(dataset / "manifest.json"),
        "runtime": study.environment(), "source_sha256": {}, "plans": {}}
    for mode, plan in protocol["plans"].items():
        approved = study.approved_sessions(roster, plan)
        binding = study.numeric_binding(study.load_training(dataset, "svc", names, approved), names)
        graph_path = dataset / f"training-topology-{mode}.json"
        atomic_json(graph_path, {"sessions": [{"session_id": sid} for sid in approved["train"]], "edges": []})
        reg["plans"][mode] = {"approved": approved, "services": [{"service": "svc", **binding}],
            "training_graph_sha256": study.file_hash(graph_path)}
    regpath = root / "registration"
    atomic_json(regpath / "protocol.json", protocol)
    atomic_json(regpath / "algorithm-contract.json", base)
    data.finish(regpath, reg)
    return dataset, base, protocol, reg, regpath


def roster48():
    result = []
    for day in (1, 2):
        for ri, role in enumerate(("train", "validation")):
            buckets = {"fresh": [], "continuing": []}
            for pi, traffic in enumerate(("1", "4", "10", "variable")):
                for mi, mix in enumerate(("balanced", "read-heavy", "write-heavy")):
                    condition = "fresh" if (pi+mi+ri+day) % 2 == 0 else "continuing"
                    buckets[condition].append({"session_id": f"{day}-{role}-{traffic}-{mix}", "day": day,
                        "partition": role, "source": "bank", "healthy": True, "traffic": traffic,
                        "mix": mix, "condition": condition, "actual_date_istanbul": f"2026-11-0{day}"})
            for i, pair in enumerate(zip(buckets["fresh"], buckets["continuing"])):
                for row in pair:
                    result.append({**row, "split_group": f"{day}:{role}:{i}"})
    return result


class TwoDaySelectionTests(unittest.TestCase):
    def test_complete_grid_accepts_and_cross_role_group_or_date_is_rejected(self):
        data.validate_selection(roster48())
        for change in (lambda rows: rows[0].update(split_group=rows[12]["split_group"]),
                       lambda rows: rows[0].update(actual_date_istanbul="2026-11-02"),
                       lambda rows: rows[0].update(healthy=False),
                       lambda rows: rows.append(dict(rows[0]))):
            rows = roster48()
            change(rows)
            with self.assertRaises(ValueError):
                data.validate_selection(rows)

    def test_graph_merge_sums_edges_and_rejects_heldout_sessions(self):
        edge = {"dataset": "Bank", "caller": "a", "callee": "b", "span_links": 2, "first_unix_ns": 10, "last_unix_ns": 20}
        graphs = [{"sessions": [{"session_id": sid}], "edges": [dict(edge)]} for sid in ("train1", "train2")]
        merged = data.merge_graphs(graphs, {"train1", "train2"})
        self.assertEqual(4, merged["edges"][0]["span_links"])
        with self.assertRaisesRegex(ValueError, "Held-out"):
            data.merge_graphs(graphs, {"train1"})

    def test_cross_day_loader_never_materializes_day_two_nan_values(self):
        with unit_directory() as directory:
            dataset, base, _, reg, _ = fixture(directory)
            rows = pq.read_table(dataset / "bank-matrix.parquet").to_pylist()
            for row in rows:
                if row["session_id"].startswith("day2"):
                    row.update({n: float("nan") for n in base["features"]["allowlist"]})
            pq.write_table(pa.Table.from_pylist(rows), dataset / "bank-matrix.parquet")
            loaded = study.load_training(dataset, "svc", base["features"]["allowlist"], reg["plans"]["cross_day"]["approved"])
            self.assertEqual((40, 10), (len(loaded["train"]["keys"]), len(loaded["validation"]["keys"])))
            self.assertEqual({"day1-train"}, {r["session_id"] for r in loaded["train"]["keys"]})
            with self.assertRaisesRegex(ValueError, "non-finite"):
                study.load_training(dataset, "svc", base["features"]["allowlist"], reg["plans"]["joint"]["approved"])

    def test_loader_rejects_role_overlap_and_future_observations(self):
        with unit_directory() as directory:
            dataset, base, _, reg, _ = fixture(directory)
            approved = copy.deepcopy(reg["plans"]["cross_day"]["approved"])
            approved["train"] = approved["evaluation"]
            with self.assertRaisesRegex(ValueError, "Held-out"):
                study.load_training(dataset, "svc", base["features"]["allowlist"], approved)
            rows = pq.read_table(dataset / "windows.parquet").to_pylist()
            rows[0]["maximum_used_unix_ns"] = rows[0]["asof_unix_ns"] + 1
            pq.write_table(pa.Table.from_pylist(rows), dataset / "windows.parquet")
            with self.assertRaisesRegex(ValueError, "Future"):
                study.load_training(dataset, "svc", base["features"]["allowlist"], reg["plans"]["cross_day"]["approved"])

    def test_individually_valid_guard_keys_are_bound_even_without_full_vector(self):
        with unit_directory() as directory:
            dataset, base, _, reg, _ = fixture(directory)
            win = pq.read_table(dataset / "windows.parquet").to_pylist()
            matrix = pq.read_table(dataset / "bank-matrix.parquet").to_pylist()
            for w, row in zip(win, matrix):
                if w["session_id"] == "day1-validation" and w["window_index"] == 9:
                    w["eligible_for_bank_scoring"] = False
                    row["history_trace_latency_p50_seconds"] = None
            pq.write_table(pa.Table.from_pylist(win), dataset / "windows.parquet")
            pq.write_table(pa.Table.from_pylist(matrix), dataset / "bank-matrix.parquet")
            loaded = study.load_training(dataset, "svc", base["features"]["allowlist"], reg["plans"]["cross_day"]["approved"])
            binding = study.numeric_binding(loaded, base["features"]["allowlist"])
            self.assertEqual((9, 10), (binding["validation"]["rows"], binding["guards"]["current_latency_upper"]["rows"]))
            loaded["guards"]["current_latency_upper"]["values"][-1] = 999
            self.assertNotEqual(binding, study.numeric_binding(loaded, base["features"]["allowlist"]))

    def test_protocol_refuses_day_two_calibration_for_cross_day_plan(self):
        protocol = study.read(study.SPEC)
        study.validate_protocol(protocol)
        protocol["plans"]["cross_day"]["calibration_days"] = [1, 2]
        with self.assertRaisesRegex(ValueError, "Day-two"):
            study.validate_protocol(protocol)

    def test_table_integrity_check_reads_numeric_table_keys_only(self):
        with unit_directory() as directory:
            root = Path(directory)
            names = study.read(study.BASE_SPEC)["features"]["allowlist"]
            windows, matrix = [], []
            for n in range(30):
                w = window("s", "train", n)
                windows.append(w)
                matrix.append({**{k: w[k] for k in data.KEYS}, **dict.fromkeys(names, float("nan"))})
            pq.write_table(pa.Table.from_pylist(windows), root / "windows.parquet")
            pq.write_table(pa.Table.from_pylist(matrix), root / "bank-matrix.parquet")
            with patch.object(data.pq, "read_table", wraps=pq.read_table) as reader:
                self.assertEqual(30, data.verify_tables(root, [{"session_id": "s", "partition": "train"}], names, ["svc"])["windows"])
            calls = [c for c in reader.call_args_list if Path(c.args[0]).name == "bank-matrix.parquet"]
            self.assertEqual([list(data.KEYS)], [c.kwargs["columns"] for c in calls])

    def test_registration_refuses_source_input_and_protocol_changes(self):
        for change in ("source", "input", "protocol"):
            with self.subTest(change=change), unit_directory() as directory:
                dataset, _, _, _, regpath = fixture(directory, trees=200)
                with patch.object(data, "verify_inputs", return_value={"passed": True}), patch.object(study, "source_hashes", return_value={}):
                    self.assertEqual(dataset, study.registered(regpath)[3])
                    if change == "source":
                        with patch.object(study, "source_hashes", return_value={"changed": "x"}), self.assertRaisesRegex(ValueError, "source changed"):
                            study.registered(regpath)
                    else:
                        (dataset / "manifest.json" if change == "input" else regpath / "protocol.json").write_text("{}", encoding="utf-8")
                        with self.assertRaisesRegex(ValueError, "changed|checksum"):
                            study.registered(regpath)


class TwoDayScoringTests(unittest.TestCase):
    def test_batch_predictions_match_existing_single_row_semantics_including_unknown(self):
        with unit_directory() as directory:
            dataset, base, _, reg, _ = fixture(directory)
            names = base["features"]["allowlist"]
            loaded = study.load_training(dataset, "svc", names, reg["plans"]["cross_day"]["approved"])
            x, val = (np.asarray(loaded[r]["values"]) for r in ("train", "validation"))
            rows = study.numeric_rows(dataset, "svc", ["day2-validation"])
            for i in (7, 8, 9):
                rows[i][0]["eligible_for_bank_scoring"] = False
                rows[i][1]["history_trace_latency_p50_seconds"] = None
            rows[8][1]["trace_error_fraction"] = .2
            rows[9][0]["quality"]["counts"]["trace_latency_p50_seconds"] = 0
            for method in METHODS:
                detector = V2ServiceDetector(method, names, base).fit(x).calibrate(val,
                    {h: d["values"] for h, d in loaded["guards"].items()} if method == "hybrid_if_guards" else None)
                batch = study.predict_batch(detector, rows)
                for actual, (w, row) in zip(batch, rows):
                    guard_valid = {h: guard_eligibility(w, row, f)[0] for h, f in study.HEADS.items()}
                    single = detector.predict_one(row, w["eligible_for_bank_scoring"], guard_valid if detector.guards else None)
                    self.assertEqual(single["alarm"], actual["alarm"])
                    for head in single["heads"]:
                        self.assertEqual(single["heads"][head]["alarm"], actual["heads"][head]["alarm"])
                        self.assertEqual(single["heads"][head]["score"], actual["heads"][head]["score"])

    def test_unknown_is_not_negative_and_interrupts_an_alarm_episode(self):
        rows = [{"session_id": "s", "window_index": i, "alarm": value} for i, value in enumerate((True, True, None, True, False))]
        result = study.healthy_counts(rows, 10)
        self.assertEqual((3, 1, 1, 2), tuple(result[k] for k in ("false_positive", "true_negative", "unknown", "alarm_episodes")))
        self.assertEqual(.75, result["false_alarm_fraction_decided"])
        self.assertEqual(.8, result["decision_coverage"])

    def test_system_requires_all_services_and_any_observed_alarm_wins(self):
        rows = [{"session_id": "s", "service": service, "window_index": 0, "asof_unix_ns": 10,
            "method": method, "alarm": True if service == "a" else None} for method in METHODS for service in ("a", "b")]
        summary = study.summarize(rows, ["a", "b"])
        self.assertTrue(all(v["false_positive"] == 1 for v in summary["methods"].values()))
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            study.summarize(rows[:-1], ["a", "b"])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            study.summarize(rows + [rows[0]], ["a", "b"])


class TwoDayExecutionTests(unittest.TestCase):
    def setup_execution(self, root, stack):
        dataset, base, protocol, reg, regpath = fixture(root)
        stack.enter_context(patch.object(study, "MODELS", Path(root) / "models"))
        stack.enter_context(patch.object(data, "LOCK", Path(root) / "control/experiment.lock"))
        stack.enter_context(patch.object(data, "BATCH_LOCK", Path(root) / "control/batch.lock"))
        stack.enter_context(patch.object(study, "registered", return_value=(reg, protocol, base, dataset)))
        stack.enter_context(patch.object(study, "protect_history", return_value={}))
        stack.enter_context(patch.object(study, "source_hashes", return_value={}))
        return dataset, base, protocol, reg, regpath

    def test_fit_both_bundles_and_evaluate_without_labels_then_verify_without_pickle(self):
        with unit_directory() as root, ExitStack() as stack:
            _, _, _, _, regpath = self.setup_execution(root, stack)
            joint, cross, evaluation = (Path(root) / "models" / n for n in ("joint", "cross", "evaluation"))
            original_read = Path.read_text
            def no_labels(path, *args, **kwargs):
                if path.name in {"evaluation-labels.jsonl", "incidents.jsonl"}:
                    raise AssertionError("Labels entered fitting/scoring")
                return original_read(path, *args, **kwargs)
            with patch.object(Path, "read_text", no_labels), patch("builtins.print"):
                self.assertEqual(4, study.fit("joint", joint, regpath)["models"])
                self.assertEqual(4, study.fit("cross_day", cross, regpath)["models"])
                result = study.evaluate(cross, joint, evaluation, regpath)
            self.assertEqual((True, 40, 1), (result["passed"], result["predictions"], result["evaluation_sessions"]))
            self.assertFalse(data.BATCH_LOCK.exists())
            with patch.object(study.joblib, "load", side_effect=AssertionError("pickle loaded during verification")):
                self.assertTrue(study.verify_bundle(joint)["passed"])
                self.assertTrue(study.verify_evaluation(evaluation)["passed"])
            with self.assertRaisesRegex(ValueError, "already exists"):
                study.fit("joint", joint, regpath)
            (cross / "models.joblib").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "checksum"):
                study.verify_bundle(cross)

    def test_fit_rejects_numeric_change_after_registration_and_preserves_partial_output(self):
        with unit_directory() as root, ExitStack() as stack:
            dataset, _, _, _, regpath = self.setup_execution(root, stack)
            rows = pq.read_table(dataset / "bank-matrix.parquet").to_pylist()
            rows[0]["cpu_cores"] += 1
            pq.write_table(pa.Table.from_pylist(rows), dataset / "bank-matrix.parquet")
            out = Path(root) / "models/failed"
            with self.assertRaisesRegex(ValueError, "numeric"):
                study.fit("joint", out, regpath)
            self.assertEqual("failed", study.read(out / "manifest.json")["status"])
            self.assertFalse(data.BATCH_LOCK.exists())

    def test_recovery_refuses_live_owner_and_preserves_dead_partial_output(self):
        with unit_directory() as root, ExitStack() as stack:
            self.setup_execution(root, stack)
            path = Path(root) / "models/partial"
            atomic_json(path / "manifest.json", {"schema": "bank-two-day-model/1.0", "status": "fitting"})
            owner = {"kind": "two-day-study", "pid": 123, "output_path": str(path)}
            atomic_json(data.BATCH_LOCK, owner)
            with patch.object(study, "process_alive", return_value=True), self.assertRaisesRegex(ValueError, "still alive"):
                study.recover(path)
            self.assertTrue(data.BATCH_LOCK.exists())
            with patch.object(study, "process_alive", return_value=False):
                self.assertFalse(study.recover(path)["retry_allowed"])
            self.assertFalse(data.BATCH_LOCK.exists())
            self.assertEqual("interrupted", study.read(path / "manifest.json")["status"])


if __name__ == "__main__":
    unittest.main()
