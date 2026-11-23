import unittest

from ml_models.evidence_fusion import fuse_window


class EvidenceFusionTests(unittest.TestCase):
    def fuse(self, rows, application=True, ml=False):
        return fuse_window(ml_alarm=ml, application_alarm=application,
                           cpu_rows=rows, expected_services=["account", "transfer"])

    def row(self, service, alarm, rate=0.0):
        return {"service": service, "alarm": alarm, "throttled_seconds_per_second": rate}

    def test_downstream_ml_alarm_can_receive_independent_account_evidence(self):
        result = self.fuse([self.row("account", True, .7), self.row("transfer", False)], ml=True)
        self.assertTrue(result["signals"]["cpu_supported_r2"])
        self.assertEqual("account", result["ml_source_candidate"])
        self.assertFalse(result["causal_proof"])

    def test_application_alarm_survives_missing_cpu_telemetry(self):
        result = self.fuse([])
        self.assertTrue(result["signals"]["application"])
        self.assertIsNone(result["signals"]["cpu_supported_application"])
        self.assertIsNone(result["application_source_candidate"])

    def test_positive_but_partial_cpu_data_does_not_fabricate_unique_source(self):
        result = self.fuse([self.row("account", True, .7)])
        self.assertTrue(result["signals"]["calibrated_pressure"])
        self.assertEqual(["transfer"], result["missing_cpu_decisions"])
        self.assertIsNone(result["cpu_source_candidate"])

    def test_resource_pressure_does_not_imply_application_fault(self):
        result = self.fuse([self.row("account", True, .7), self.row("transfer", False)], application=False)
        self.assertTrue(result["signals"]["calibrated_pressure"])
        self.assertFalse(result["signals"]["application"])
        self.assertFalse(result["signals"]["cpu_supported_application"])
        self.assertIsNone(result["application_source_candidate"])

    def test_unknown_is_not_zero_or_false(self):
        result = self.fuse([self.row("account", False), self.row("transfer", None, None)], application=None)
        self.assertIsNone(result["signals"]["calibrated_pressure"])
        self.assertIsNone(result["signals"]["cpu_supported_application"])
        self.assertFalse(result["signals"]["cpu_supported_r2"])

    def test_tied_cpu_sources_abstain_and_are_order_independent(self):
        rows = [self.row("account", True, .7), self.row("transfer", True, .7)]
        self.assertEqual(self.fuse(rows), self.fuse(reversed(rows)))
        self.assertEqual("tied", self.fuse(rows)["source_status"])
        self.assertIsNone(self.fuse(rows)["application_source_candidate"])

    def test_invalid_or_duplicate_cpu_evidence_fails(self):
        for rows in ([self.row("account", True, None)], [self.row("account", True, float("nan"))],
                     [self.row("account", False, -1)], [self.row("other", False)],
                     [self.row("account", False), self.row("account", False)], [self.row("account", 1)]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.fuse(rows)

    def test_labels_and_injection_target_are_not_accepted_inputs(self):
        with self.assertRaises(TypeError):
            fuse_window(ml_alarm=False, application_alarm=False, cpu_rows=[],
                        expected_services=["account"], target="account")
