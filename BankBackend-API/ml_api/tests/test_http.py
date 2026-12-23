from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from experiments.protocol import REPO
from ml_api.inference import FrozenInference
from ml_api.server import make_handler


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = FrozenInference()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cls.engine, "http-test"))
        cls.server.daemon_threads = True
        cls.thread = threading.Thread(target=cls.server.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
        cls.thread.start()
        cls.url = "http://127.0.0.1:" + str(cls.server.server_port)
        cls.example = json.loads((REPO / "assets/ml-api-example.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join(timeout=3)
        cls.server.server_close()

    def request(self, path="/analyze-window", body=None, raw=None, content_type="application/json"):
        data = raw if raw is not None else json.dumps(body if body is not None else self.example).encode()
        request = Request(self.url + path, data=data, headers={"Content-Type": content_type})
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as response:
            return response.code, json.loads(response.read())
        with response:
            return response.status, json.loads(response.read())

    def test_actual_http_analysis_preserves_source_and_model_identity(self):
        status, result = self.request()
        self.assertEqual(200, status)
        self.assertEqual("bank-account", result["evidence"]["application_source_candidate"])
        self.assertEqual(self.engine.identities, result["identities"])

    def test_invalid_json_duplicate_fields_and_nan_are_http_400(self):
        for raw in (b"{", b'{"schema":1,"schema":2}', b'{"cpu":NaN}'):
            with self.subTest(raw=raw):
                status, result = self.request(raw=raw)
                self.assertEqual(400, status)
                self.assertEqual("invalid_request", result["error"]["code"])

    def test_unknown_label_field_is_http_400(self):
        self.assertEqual(400, self.request(body={**self.example, "root_service": "bank-account"})[0])

    def test_recorded_demo_serves_healthy_risk_and_masked_windows(self):
        with urlopen(self.url + "/demo-windows", timeout=5) as response:
            self.assertEqual(200, response.status)
            self.assertEqual("application/json", response.headers.get_content_type())
            windows = json.load(response)["windows"]
        self.assertFalse(windows["healthy"]["response"]["evidence"]["signals"]["application"])
        self.assertEqual("no_gateway_5xx", windows["healthy"]["http_source"]["status"])
        self.assertTrue(windows["risk-503"]["response"]["evidence"]["signals"]["application"])
        self.assertEqual({"bank-risk": 77}, windows["risk-503"]["http_source"]["support"])
        self.assertEqual(windows["risk-503"]["response"], windows["missing-link"]["response"])
        self.assertEqual({"server_spans": 99, "known_status": 99, "client_errors": 0, "server_errors": 77},
                         windows["risk-503"]["http_status_counts"]["bank-gateway"])
        self.assertEqual(windows["risk-503"]["http_status_counts"], windows["missing-link"]["http_status_counts"])
        self.assertEqual("unresolved_traces", windows["missing-link"]["http_source"]["status"])
        self.assertIsNone(windows["missing-link"]["http_source"]["candidate"])

    def test_body_limit_content_type_and_missing_route(self):
        self.assertEqual(413, self.request(raw=b" " * 65537)[0])
        self.assertEqual(415, self.request(content_type="text/plain")[0])
        self.assertEqual(404, self.request(path="/missing")[0])

    def test_capture_lock_blocks_replay_without_touching_real_experiments(self):
        with tempfile.TemporaryDirectory(prefix="ml-api-http-", dir=REPO.parent / "tmp") as directory:
            local = Path(directory).resolve()
            self.assertTrue(local.is_relative_to((REPO.parent / "tmp").resolve()))
            (local / "experiment.lock").write_text("test", encoding="utf-8")
            with patch("ml_api.server.CONTROL", local):
                status, body = self.request()
            self.assertEqual(503, status)
            self.assertEqual("experiment_active", body["error"]["code"])

    def test_large_negative_number_returns_validation_error(self):
        body = json.loads(json.dumps(self.example))
        body["services"][0]["features"]["cpu_cores"] = -(10**500)
        self.assertEqual(400, self.request(body=body)[0])

    def test_health_and_model_info_are_real_http_routes(self):
        for path in ("/health", "/model-info"):
            with urlopen(self.url + path, timeout=5) as response:
                result = json.loads(response.read())
                self.assertEqual(200, response.status)
                self.assertFalse(result["live_ingestion"])
                self.assertEqual(self.engine.identities, result["identities"])

    def test_history_route_serves_the_requested_snapshot_and_reports_expiry(self):
        snapshot = {"epoch": 2, "response": {"asof_unix_ns": "1700000000000000000"},
                    "request_json": json.dumps(self.example)}
        path = self.url + "/monitor/window/live%20test/2/1700000000000000000"
        with patch("ml_api.server.live_store.window", return_value=snapshot) as lookup:
            with urlopen(path, timeout=5) as response:
                self.assertEqual(snapshot, json.load(response))
            lookup.assert_called_once_with("http-test", "live test", 2, "1700000000000000000")
        with patch("ml_api.server.live_store.window", return_value=None):
            with self.assertRaises(HTTPError) as error:
                urlopen(path, timeout=5)
            with error.exception as response:
                self.assertEqual(404, response.code)
                self.assertEqual("window_unavailable", json.load(response)["error"]["code"])
