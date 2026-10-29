"""Admit separate forward-only Bank test features without changing fitted inputs."""
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from ml_data.features import check_partitions
from ml_data.prepare import sha256, verify_prepared
from ml_models.study import REPO


def unix_ns(value):
    delta = datetime.fromisoformat(value)-datetime(1970, 1, 1, tzinfo=timezone.utc)
    return (delta.days*86400+delta.seconds)*1_000_000_000+delta.microseconds*1000


def prepared_record(features, manifest):
    path = Path(manifest["prepared_path"])
    if sha256(path / "manifest.json") != manifest["prepared_manifest_sha256"]:
        raise ValueError("Prepared source manifest differs from feature provenance")
    verify_prepared(path)
    record = json.loads((path / "manifest.json").read_text())
    # Bind process identities to the exact source manifests admitted by the adapter.
    source_hashes = {str(Path(row["path"]).resolve()): row["sha256"] for row in record["sources"]}
    processes, images = set(), {}
    for session in record["sessions"]:
        if session["source"] != "bank":
            continue
        file = Path(session["source_path"]) / "manifest.json"
        if source_hashes.get(str(file.resolve())) != sha256(file):
            raise ValueError("A Bank source manifest differs from prepared provenance")
        run = json.loads(file.read_text())
        if run["status"] != "completed" or run["run_id"] != session["session_id"].removeprefix("bank:"):
            raise ValueError("Incomplete or mismatched Bank session")
        session_processes = set()
        for service in manifest["policy"]["bank_services"]:
            item = run["stack_before"][service]
            session_processes.add((service, item["started_at"]))
            if service in images and images[service] != item["image_id"]:
                raise ValueError("Application images differ within the feature cohort")
            images[service] = item["image_id"]
        processes |= session_processes
    return record, processes, images


def admit_separate_test(bundle, frozen, training, test, train_manifest, test_manifest):
    if training.resolve() == test.resolve():
        raise ValueError("Separate test features must differ from fitted features")
    if test_manifest["schema"] != train_manifest["schema"] or test_manifest["policy"] != train_manifest["policy"]:
        raise ValueError("Test schema/feature policy differs from training")
    if test_manifest["source_sha256"] != train_manifest["source_sha256"]:
        raise ValueError("Test feature implementation differs from training")
    with zipfile.ZipFile(bundle / "model-sources.zip") as archive:
        if archive.read("ml_models/detectors.py") != (REPO / "ml_models/detectors.py").read_bytes():
            raise ValueError("Scoring implementation differs from the frozen detector")
    trained, train_processes, train_images = prepared_record(training, train_manifest)
    heldout, test_processes, test_images = prepared_record(test, test_manifest)
    if not heldout["sessions"] or any(row["source"] != "bank" or row["role"] != "test" for row in heldout["sessions"]):
        raise ValueError("Separate evaluation features must contain only nonempty Bank test sessions")
    if any(row["partition"] != "test" for row in test_manifest["sessions"]):
        raise ValueError("Non-test sessions entered the evaluation feature manifest")
    fit_ids = {row["session_id"] for row in trained["sessions"]}
    test_ids = {row["session_id"] for row in heldout["sessions"]}
    if fit_ids & test_ids:
        raise ValueError("Test session identities overlap fitted inputs")
    check_partitions(trained["sessions"]+heldout["sessions"])
    groups = {row["split_group"] for row in heldout["sessions"]}
    if groups & {row["split_group"] for row in trained["sessions"]} or train_processes & test_processes:
        raise ValueError("Test application lifecycles overlap fitted inputs")
    if train_images != test_images:
        raise ValueError("Test applications differ from the training images")
    frozen_ns = unix_ns(frozen["frozen_at_utc"])
    if any(row["start_unix_ns"]-row["config"]["warmup_seconds"]*1_000_000_000 < frozen_ns for row in heldout["sessions"]):
        raise ValueError("Forward test capture predates model freezing")
    if test_ids != {row["session_id"] for row in test_manifest["sessions"]}:
        raise ValueError("Test feature/prepared session sets differ")
    return {"passed": True, "test_sessions": len(test_ids), "test_lifecycle_groups": len(groups),
        "fitted_session_overlap": 0, "application_process_overlap": 0,
        "feature_policy_and_code_identical": True, "application_images_identical": True,
        "all_test_capture_after_freezing": True}
