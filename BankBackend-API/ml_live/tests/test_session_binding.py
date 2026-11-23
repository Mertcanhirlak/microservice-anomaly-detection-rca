import copy
from http.server import ThreadingHTTPServer
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from experiments.protocol import REPO, atomic_json
from ml_api.inference import FrozenInference
from ml_api.server import make_handler
from ml_live import session_binding as binding


class SessionBindingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=REPO.parent / "tmp")
        self.root = Path(self.temporary.name)
        self.control = self.root / "experiments/control"
        self.run = self.root / "experiments/runs/test"
        self.study = self.root / "experiments/studies/test"
        self.example = json.loads((REPO / "assets/ml-api-example.json").read_bytes())
        atomic_json(self.study / "protocol.json", {"schema": binding.SCHEMA})
        atomic_json(self.control / "experiment.lock", {"pid": os.getpid(), "run_id": "capture", "run_path": str(self.run)})
        atomic_json(self.control / "fault-study.lock", {"pid": os.getpid(), "study_path": str(self.study)})
        self.grant = {"token": "test-session-token", "pid": os.getpid(), "run_id": "capture", "run_path": str(self.run),
            "study_path": str(self.study), "api_instance_id": "test-api", "expires_unix_ns": str(time.time_ns() + 10**12),
            "protocol_sha256": hashlib.sha256((self.study / "protocol.json").read_bytes()).hexdigest(),
            "reference_start_unix_ns": self.example["reference_start_unix_ns"],
            "capture_start_unix_ns": self.example["capture_start_unix_ns"], "window_count": 21}
        atomic_json(self.control / "live-session.json", self.grant)
        self.patches = [patch.object(binding, "REPO", self.root), patch.object(binding, "RUNS", self.root / "experiments/runs"),
            patch.object(binding, "CONTROL", self.control), patch.object(binding, "LOCK", self.control / "experiment.lock"),
            patch.object(binding, "GRANT", self.control / "live-session.json")]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temporary.cleanup()

    def test_permission_requires_token_owner_protocol_and_instance(self):
        self.assertIsNotNone(binding.load(self.grant["token"], "test-api", self.example))
        self.assertIsNone(binding.load(None, "test-api"))
        self.assertIsNone(binding.load("wrong", "test-api"))
        self.assertIsNone(binding.load(self.grant["token"], "other-api"))
        with patch.object(binding, "process_alive", return_value=False):
            self.assertIsNone(binding.load(self.grant["token"]))
        atomic_json(self.study / "protocol.json", {"schema": binding.SCHEMA, "changed": True})
        self.assertIsNone(binding.load(self.grant["token"]))

    def test_timestamps_index_expiry_and_unrelated_capture_fail_closed(self):
        for key, value in (("window_index", 21), ("window_index", -1), ("window_index", True), ("reference_start_unix_ns", "1"), ("capture_start_unix_ns", "1")):
            body = {**self.example, key: value}
            self.assertIsNone(binding.load(self.grant["token"], "test-api", body))
        atomic_json(self.control / "experiment.lock", {"pid": os.getpid(), "run_id": "other", "run_path": str(self.run)})
        self.assertIsNone(binding.load(self.grant["token"]))
        atomic_json(self.control / "live-session.json", {**self.grant, "expires_unix_ns": "0"})
        self.assertIsNone(binding.load(self.grant["token"]))

    def test_real_http_only_bound_windows_pass_and_labels_still_rejected(self):
        with patch("ml_api.server.CONTROL", self.control):
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(FrozenInference(), "test-api"))
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
            thread.start()
            try:
                for token, body, expected in ((None, self.example, 503), ("wrong", self.example, 503),
                    (self.grant["token"], self.example, 200), (self.grant["token"], {**self.example, "window_index": 21}, 503),
                    (self.grant["token"], {**self.example, "target": "bank-account"}, 400)):
                    headers = {"Content-Type": "application/json"}
                    if token:
                        headers[binding.HEADER] = token
                    request = Request(f"http://127.0.0.1:{server.server_port}/analyze-window", data=json.dumps(body).encode(), headers=headers)
                    try:
                        response = urlopen(request, timeout=5)
                    except HTTPError as error:
                        response = error
                    with response:
                        self.assertEqual(expected, response.status)
            finally:
                server.shutdown()
                thread.join(timeout=3)
                server.server_close()

    def test_plain_replay_remains_blocked_for_corrupt_or_unregistered_locks(self):
        (self.control / "live-session.json").unlink()
        self.assertTrue(binding.blocks_collection())
        (self.control / "experiment.lock").write_text("broken")
        self.assertIsNone(binding.load("test-session-token"))

    def test_transient_lock_read_error_recovers_and_persistent_error_fails_closed(self):
        original = Path.read_bytes
        denied = [True]

        def read_once_blocked(path):
            if path == binding.LOCK and denied:
                denied.pop()
                raise PermissionError("concurrent replacement")
            return original(path)

        with patch.object(Path, "read_bytes", read_once_blocked), patch.object(binding.time, "sleep") as sleep:
            self.assertEqual(self.grant, binding.load(self.grant["token"]))
            sleep.assert_called_once_with(.025)

        def read_always_blocked(path):
            if path == binding.LOCK:
                raise PermissionError("locked")
            return original(path)

        with patch.object(Path, "read_bytes", read_always_blocked), patch.object(binding.time, "sleep") as sleep:
            self.assertIsNone(binding.load(self.grant["token"]))
            self.assertEqual(3, sleep.call_count)
