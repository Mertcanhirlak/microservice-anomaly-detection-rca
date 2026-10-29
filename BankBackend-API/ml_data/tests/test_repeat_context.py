import copy
import unittest
from ml_data.repeat_context import audit_contexts


def context(start):
    return {"stack": {"a": {"status": "running", "image_id": "image-1", "started_at": start}},
        "host": {"cpu_load_percent": 12}}


def items():
    rows = []
    for group, role, start in (("one", "train_candidate", "time-1"), ("two", "validation", "time-2")):
        for condition in ("fresh", "reused"):
            before, after = context(start), context(start)
            document = {"stack_before": copy.deepcopy(before["stack"]), "config": {"partition": role, "lifecycle_group": group}}
            rows.append(({"condition": condition}, before, after, document))
    return rows


class RepeatContextTests(unittest.TestCase):
    def test_actual_process_groups_and_roles_are_verified(self):
        result = audit_contexts(items(), {"a"})
        self.assertEqual((2, 2, 1, 1), (result["observed_lifecycle_groups"], result["verified_reused_pairs"],
            result["training_lifecycle_groups"], result["validation_lifecycle_groups"]))

    def test_restart_between_reused_sessions_is_not_mistaken_for_independence(self):
        rows = items()
        for record in (rows[1][1]["stack"], rows[1][2]["stack"], rows[1][3]["stack_before"]):
            record["a"]["started_at"] = "unexpected-restart"
        with self.assertRaisesRegex(ValueError, "reused session"):
            audit_contexts(rows, {"a"})

    def test_declared_fresh_group_without_observed_restart_is_rejected(self):
        rows = items()
        for record in (rows[2][1]["stack"], rows[2][2]["stack"], rows[2][3]["stack_before"]):
            record["a"]["started_at"] = "time-1"
        with self.assertRaisesRegex(ValueError, "fresh group"):
            audit_contexts(rows, {"a"})

    def test_restart_within_measurement_and_image_changes_are_rejected(self):
        rows = items()
        rows[0][2]["stack"]["a"]["started_at"] = "during-run"
        with self.assertRaisesRegex(ValueError, "during a measured"):
            audit_contexts(rows, {"a"})
        rows = items()
        rows[0][2]["stack"]["a"]["image_id"] = "other-image"
        with self.assertRaisesRegex(ValueError, "image changed"):
            audit_contexts(rows, {"a"})
