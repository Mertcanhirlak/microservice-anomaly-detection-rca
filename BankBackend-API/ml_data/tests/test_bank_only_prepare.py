import unittest
from pathlib import Path

from experiments.tests.test_protocol import unit_directory
from ml_data.prepare import build, verify_prepared


class BankOnlyPrepareTests(unittest.TestCase):
    def test_bank_only_preparation_needs_no_external_catalog_or_downloads(self):
        with unit_directory() as directory:
            root = Path(directory)
            report = build(root / "prepared", root / "absent-research", selected_bank=[], include_rcaeval=False)
            self.assertEqual([], report["sources"])
            self.assertEqual(0, verify_prepared(root / "prepared")["sessions"])
            self.assertFalse((root / "absent-research").exists())


if __name__ == "__main__":
    unittest.main()
