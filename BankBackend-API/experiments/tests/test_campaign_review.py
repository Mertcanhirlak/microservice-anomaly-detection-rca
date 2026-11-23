"""Admission checks for a reviewed technical failure, without changing captured evidence."""
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from experiments import campaign_processing as processing
from experiments import collection_campaign as campaign
from experiments.protocol import atomic_json
from experiments.tests.test_collection_campaign import environment
from experiments.tests.test_protocol import unit_directory


@contextmanager
def failed_campaign(profile="healthy-train"):
    with unit_directory() as root, environment(root, fail_at=4):
        path = campaign.create_campaign(profile, 1, 123, recipe_version=2)
        try:
            campaign.run_campaign(path)
        except ValueError as error:
            if "Technical checks failed" not in str(error):
                raise
        with patch.object(processing, "LOCK", campaign.LOCK), patch.object(processing, "BATCH_LOCK", campaign.BATCH_LOCK):
            yield path


class CampaignReviewTests(unittest.TestCase):
    def test_failed_campaign_still_rejected_by_default(self):
        with failed_campaign() as path:
            with self.assertRaisesRegex(ValueError, "explicit technical review"):
                processing.admit([path])

    def test_review_retains_all_passed_sessions_roles_and_original_evidence(self):
        with failed_campaign() as path:
            before = {p.name: p.read_bytes() for p in path.iterdir() if p.is_file()}
            entries, sessions, duplicates = processing.admit([path], {4: "Host shutdown during warmup"})
            self.assertEqual([1, 2, 3], [r["ordinal"] for r in sessions])
            self.assertEqual({"train_candidate"}, {r["role"] for r in sessions})
            self.assertEqual([], duplicates)
            self.assertEqual("failed", entries[0]["technical_review"]["original_status"])
            self.assertEqual(4, entries[0]["technical_review"]["excluded_sessions"][0]["ordinal"])
            self.assertEqual(before, {p.name: p.read_bytes() for p in path.iterdir() if p.is_file()})

    def test_successful_sessions_cannot_be_removed_or_failed_sessions_retained(self):
        with failed_campaign() as path:
            for exclusions in ({3: "drop good run"}, {3: "drop good run", 4: "failed"}, {5: "unknown"}):
                with self.subTest(exclusions=exclusions), self.assertRaisesRegex(ValueError, "exactly the technically failed"):
                    processing.admit([path], exclusions)

    def test_review_cannot_leave_an_orphan_control_or_treatment(self):
        with failed_campaign("pilot") as path:
            with self.assertRaisesRegex(ValueError, "Incomplete matched pair"):
                processing.admit([path], {4: "Host shutdown"})

    def test_invalid_review_reasons_or_ordinals_are_rejected(self):
        with failed_campaign() as path:
            for exclusions in ({4: " "}, {True: "failed"}, {0: "failed"}, {"4": "failed"}):
                with self.subTest(exclusions=exclusions), self.assertRaisesRegex(ValueError, "positive session ordinals"):
                    processing.admit([path], exclusions)

    def test_review_never_bypasses_archive_tampering_or_an_active_lock(self):
        with failed_campaign() as path:
            atomic_json(campaign.BATCH_LOCK, {"kind": "collection-campaign", "pid": 1})
            with self.assertRaisesRegex(ValueError, "idle experiment"):
                processing.admit([path], {4: "Host shutdown"})
            campaign.BATCH_LOCK.unlink()
            (path / "technical-quality-004.json").write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "checksum"):
                processing.admit([path], {4: "Host shutdown"})


if __name__ == "__main__":
    unittest.main()
