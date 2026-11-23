"""Narrow, label-free transport permission for one preregistered capture."""

import hashlib
import hmac
import json
from pathlib import Path
import time

from experiments.protocol import CONTROL, LOCK, REPO, RUNS
from ml_models.v2_training import process_alive

GRANT = CONTROL / "live-session.json"
HEADER = "X-Bank-Live-Session"
SCHEMA = "bank-live-validation/1.0"


def read_bytes(path):
    for attempt in range(4):
        try:
            return Path(path).read_bytes()
        except PermissionError:
            if attempt == 3:
                raise
            time.sleep(.025 * 2**attempt)


def read(path):
    return json.loads(read_bytes(path))


def load(token, api_instance=None, payload=None):
    """Fail closed. A general experiment lock never grants inference access."""
    try:
        grant = read(GRANT)
        if not isinstance(token, str) or not token or not hmac.compare_digest(token, grant["token"]):
            return None
        owner, batch = read(LOCK), read(CONTROL / "fault-study.lock")
        run, study = Path(grant["run_path"]).resolve(), Path(grant["study_path"]).resolve()
        if (not run.is_relative_to(RUNS.resolve()) or not study.is_relative_to((REPO / "experiments/studies").resolve())
                or owner["run_id"] != grant["run_id"] or owner["pid"] != grant["pid"]
                or Path(owner["run_path"]).resolve() != run or batch["pid"] != grant["pid"]
                or Path(batch["study_path"]).resolve() != study or not process_alive(grant["pid"])
                or time.time_ns() > int(grant["expires_unix_ns"])
                or (api_instance is not None and grant["api_instance_id"] != api_instance)):
            return None
        protocol = read_bytes(study / "protocol.json")
        if hashlib.sha256(protocol).hexdigest() != grant["protocol_sha256"] or json.loads(protocol)["schema"] != SCHEMA:
            return None
        if payload is not None and (type(payload) is not dict or payload.get("reference_start_unix_ns") != grant["reference_start_unix_ns"]
                or payload.get("capture_start_unix_ns") != grant["capture_start_unix_ns"]
                or type(payload.get("window_index")) is not int
                or not 0 <= payload["window_index"] < grant["window_count"]):
            return None
        return grant
    except (OSError, ValueError, KeyError, TypeError):
        return None


def blocks_collection(token=None, api_instance=None, payload=None):
    active = LOCK.exists() or (CONTROL / "fault-study.lock").exists()
    return active and load(token, api_instance, payload) is None
