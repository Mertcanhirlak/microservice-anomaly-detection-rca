import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT.parent / "tmp/research_runtime"))
import pyarrow as pa
import pyarrow.parquet as pq
from experiments.tests.test_protocol import unit_directory
from ml_data.features import bank_partition


class PartitionTests(unittest.TestCase):
    def test_model_loader_excludes_held_out_rows_keys_and_numeric_label_canaries(self):
        policy = json.loads((ROOT / "ml_data/feature_policy.json").read_text())
        names = policy["bank_candidate_features"]
        with unit_directory() as directory:
            path = Path(directory)
            (path / "manifest.json").write_text(json.dumps({"policy": policy}))
            keys = [{"session_id": role, "service": "bank-account", "window_index": 0, "asof_unix_ns": 100}
                for role in ("train", "test")]
            windows = [{**key, "partition": key["session_id"], "eligible_for_bank_fitting": key["session_id"] == "train",
                "eligible_for_bank_scoring": True} for key in keys]
            matrix = [{**key, **{name: float(index+1) for name in names}, "numeric_fault_label_canary": 999999.}
                for index, key in enumerate(keys)]
            pq.write_table(pa.Table.from_pylist(windows), path / "windows.parquet")
            pq.write_table(pa.Table.from_pylist(matrix), path / "bank-matrix.parquet")
            with patch("ml_data.features.verify_features", return_value={"passed": True}):
                vectors, returned_keys = bank_partition(path, "train", "bank-account")
            self.assertEqual(names, vectors.column_names)
            self.assertEqual(1, vectors.num_rows)
            self.assertTrue(all(vectors[name][0].as_py() == 1 for name in names))
            self.assertEqual("train", returned_keys["session_id"][0].as_py())


if __name__ == "__main__":
    unittest.main()
