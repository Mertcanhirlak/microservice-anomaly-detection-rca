import copy
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq

from experiments.tests.test_protocol import unit_directory
from ml_models.heldout import admit_separate_test, prepared_record, unix_ns
from ml_models.evaluation import evaluate_study, verify_evaluation
from ml_models.study import sha256, fit_study
import test_models


class AdmissionTests(unittest.TestCase):
    def fixture(self, root):
        bundle = root / "model"
        train, test = root / "train-features", root / "test-features"
        from ml_models.study import REPO
        import zipfile
        bundle.mkdir()
        with zipfile.ZipFile(bundle / "model-sources.zip", "w") as archive:
            archive.write(REPO / "ml_models/detectors.py", "ml_models/detectors.py")
        metadata = {"schema": "features/fixture", "policy": {"bank_services": ["bank-account"]},
            "source_sha256": {"features.py": "same-code"}, "sessions": [{"session_id": "test", "partition": "test"}]}
        original = {"session_id": "train", "source": "bank", "role": "train_candidate", "split_group": "train-process", "dataset": "Bank", "start_unix_ns": 1, "end_unix_ns": 2, "config": {"warmup_seconds": 90}}
        heldout = {**original, "session_id": "test", "role": "test", "split_group": "test-process", "start_unix_ns": 200_000_000_000, "end_unix_ns": 300_000_000_000}
        records = [({"sessions": [original]}, {("bank-account", "old-start")}, {"bank-account": "same-image"}),
            ({"sessions": [heldout]}, {("bank-account", "new-start")}, {"bank-account": "same-image"})]
        frozen = {"frozen_at_utc": "1970-01-01T00:00:01+00:00"}
        return bundle, frozen, train, test, metadata, records

    def admit(self, fixture, metadata=None):
        bundle, frozen, train, test, meta, records = fixture
        with patch("ml_models.heldout.prepared_record", side_effect=records):
            return admit_separate_test(bundle, frozen, train, test, meta, metadata or meta)

    def test_forward_only_disjoint_matching_inputs_are_admitted(self):
        with unit_directory() as directory:
            proof = self.admit(self.fixture(Path(directory)))
            self.assertEqual(1, proof["test_sessions"])
            self.assertEqual(0, proof["application_process_overlap"])

    def test_changed_feature_policy_or_implementation_is_rejected(self):
        with unit_directory() as directory:
            fixture = self.fixture(Path(directory))
            for field, value in (("policy", {"bank_services": ["other"]}), ("source_sha256", {"features.py": "changed"}), ("schema", "changed")):
                metadata = copy.deepcopy(fixture[4])
                metadata[field] = value
                with self.assertRaises(ValueError):
                    self.admit(fixture, metadata)

    def test_relabelled_old_process_or_wrong_application_image_is_rejected(self):
        with unit_directory() as directory:
            fixture = self.fixture(Path(directory))
            fixture[-1][1][1].clear()
            fixture[-1][1][1].add(("bank-account", "old-start"))
            with self.assertRaisesRegex(ValueError, "lifecycles overlap"):
                self.admit(fixture)
            fixture[-1][1][1].clear()
            fixture[-1][1][2]["bank-account"] = "other-image"
            with self.assertRaisesRegex(ValueError, "training images"):
                self.admit(fixture)

    def test_same_session_group_or_capture_before_freezing_is_rejected(self):
        with unit_directory() as directory:
            fixture = self.fixture(Path(directory))
            heldout = fixture[-1][1][0]["sessions"][0]
            heldout["session_id"] = "train"
            with self.assertRaisesRegex(ValueError, "identities overlap"):
                self.admit(fixture)
            heldout["session_id"], heldout["split_group"] = "test", "train-process"
            with self.assertRaises(ValueError):
                self.admit(fixture)
            heldout["split_group"], heldout["start_unix_ns"] = "test-process", 80_000_000_000
            with self.assertRaisesRegex(ValueError, "predates"):
                self.admit(fixture)

    def test_non_test_or_empty_cohort_is_rejected(self):
        with unit_directory() as directory:
            fixture = self.fixture(Path(directory))
            fixture[-1][1][0]["sessions"][0]["role"] = "validation"
            with self.assertRaisesRegex(ValueError, "only nonempty Bank test"):
                self.admit(fixture)
            fixture[-1][1][0]["sessions"].clear()
            with self.assertRaisesRegex(ValueError, "only nonempty Bank test"):
                self.admit(fixture)

    def test_source_process_identity_is_hash_bound_to_prepared_provenance(self):
        with unit_directory() as directory:
            root = Path(directory)
            prepared = root / "prepared"
            prepared.mkdir()
            run = root / "run"
            run.mkdir()
            file = run / "manifest.json"
            file.write_text(json.dumps({"status": "completed", "run_id": "one", "stack_before": {"bank-account": {"started_at": "old", "image_id": "image"}}}))
            (prepared / "manifest.json").write_text(json.dumps({"sources": [{"path": str(file.resolve()), "sha256": sha256(file)}],
                "sessions": [{"source": "bank", "session_id": "bank:one", "source_path": str(run)}]}))
            meta = {"prepared_path": str(prepared), "prepared_manifest_sha256": sha256(prepared / "manifest.json"), "policy": {"bank_services": ["bank-account"]}}
            with patch("ml_models.heldout.verify_prepared"):
                self.assertEqual({("bank-account", "old")}, prepared_record(root, meta)[1])
                file.write_text("tampered")
                with self.assertRaisesRegex(ValueError, "source manifest differs"):
                    prepared_record(root, meta)

    def test_integer_nanosecond_freeze_boundary(self):
        self.assertEqual(1_123456000, unix_ns("1970-01-01T00:00:01.123456+00:00"))


class ForwardEvaluationTests(unittest.TestCase):
    def fixture(self, root):
        return test_models.BundleTests().fixture(root)

    def test_external_inference_never_fits_or_calibrates_and_preserves_bundle(self):
        with unit_directory() as directory:
            root = Path(directory)
            train, tables = self.fixture(root)
            with patch("ml_models.study.verify_features"), patch("ml_models.study.bank_partition", side_effect=lambda p, role, service: tables[role]):
                fit_study(train, root / "model")
            external = root / "external"
            external.mkdir()
            for name in ("manifest.json", "windows.parquet", "evaluation-labels.jsonl"):
                (external / name).write_bytes((train / name).read_bytes())
            original_hash = sha256(root / "model/manifest.json")
            reads = []
            def loader(path, role, service):
                reads.append((Path(path), role))
                return tables[role]
            with patch("ml_models.heldout.admit_separate_test", return_value={"passed": True}), patch("ml_models.evaluation.verify_features"), patch("ml_models.evaluation.bank_partition", side_effect=loader), patch("ml_models.detectors.ServiceDetector.fit", side_effect=AssertionError("Refit during inference")), patch("ml_models.detectors.ServiceDetector.calibrate", side_effect=AssertionError("Threshold changed")):
                result = evaluate_study(root / "model", root / "evaluation", external)
                self.assertTrue(verify_evaluation(root / "evaluation")["passed"])
            self.assertEqual([(external, "test")], reads)
            self.assertEqual(original_hash, sha256(root / "model/manifest.json"))
            self.assertTrue(result["separate_test_features"])
            self.assertFalse(result["model_refitted"])

    def test_empty_test_is_rejected_before_model_loading(self):
        with unit_directory() as directory:
            root = Path(directory)
            train, tables = self.fixture(root)
            with patch("ml_models.study.verify_features"), patch("ml_models.study.bank_partition", side_effect=lambda p, role, service: tables[role]):
                fit_study(train, root / "model")
            old = pq.read_table(train / "windows.parquet")
            pq.write_table(old.slice(0, 0), train / "windows.parquet")
            with patch("ml_models.evaluation.verify_features"), patch("ml_models.evaluation.joblib.load", side_effect=AssertionError("Empty test model loaded")):
                with self.assertRaisesRegex(ValueError, "No Bank test"):
                    evaluate_study(root / "model", root / "evaluation")
