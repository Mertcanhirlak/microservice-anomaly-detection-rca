from pathlib import Path
import unittest
from unittest.mock import patch

from scripts import validate_account_cpu_pressure_states as validation


class AccountCpuPressureValidationTests(unittest.TestCase):
    def test_source_policy_reads_paths_restored_from_the_registration_json(self):
        fit = {"candidate_threshold": .003, "study": "source-study"}
        rule = {"schema": "bank-account-positive-pressure-threshold/1.0", "calibration": fit}
        design = {"schema": "bank-account-cpu-pressure-states/1.0", "reference": {"rule_sha256": "rule-sha"},
                  "evaluator_sha256": "implementation", "policy": {
                      "target": "bank-account", "context": validation.states.CONTEXT,
                      "early_above_sn_per_sn": 0.0, "confirmed_above_sn_per_sn": .003,
                  }}
        with (patch.object(validation, "read_sealed", side_effect=[(rule, "rule-sha"), (design, "design-sha")]) as read,
              patch.object(validation.live, "hashed", return_value="implementation"),
              patch.object(validation, "calibration", return_value=fit)):
            result = validation.source_policy("rule.json", "design.json")
        self.assertEqual([Path("rule.json").resolve(), Path("design.json").resolve()],
                         [args.args[0] for args in read.call_args_list])
        self.assertEqual("rule-sha", result["threshold_rule"]["sha256"])

    def test_unknown_is_preserved_and_confirmation_matches_positive_threshold(self):
        rows = [
            {"state": state, "decisions": {validation.SIGNAL: signal, validation.CONFIRM: positive}}
            for state, signal, positive in (
                ("unknown", None, None), ("clear", False, False), ("early", True, False), ("confirmed", True, True)
            )
        ]
        validation.equivalent_decisions([{"windows": rows}], [])
        with self.assertRaisesRegex(ValueError, "Window differs"):
            validation.equivalent_decisions([{"windows": [{**rows[0], "state": "clear"}]}], [])

    def test_first_confirmation_cannot_be_shifted_to_the_early_window(self):
        first_signal = {"index": 7, "delivery_seconds": 34.5}
        confirmed = {"index": 9, "delivery_seconds": 54.5}
        event = {"first_pressure_signal": {**first_signal, "state": "early"},
                 "first_confirmation": {**confirmed, "state": "confirmed"},
                 "first_alarm": {validation.SIGNAL: first_signal, validation.CONFIRM: confirmed}}
        validation.equivalent_decisions([], [event])
        with self.assertRaisesRegex(ValueError, "First alarm differs"):
            validation.equivalent_decisions([], [{**event, "first_confirmation": event["first_pressure_signal"]}])
