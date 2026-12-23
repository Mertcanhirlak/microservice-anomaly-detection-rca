"""Loopback HTTP transport for prepared-window development inference."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import re
import socket
from urllib.parse import unquote
import uuid

from experiments.protocol import CONTROL, REPO
from ml_api.inference import FrozenInference, RequestError
from ml_api import live_store
from ml_live import session_binding

MAX_BODY = 65536
MONITOR_WINDOW = re.compile(r"/monitor/window/([^/]{1,384})/([0-9]{1,9})/([0-9]{1,20})")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise RequestError("Duplicate JSON field")
        result[key] = value
    return result


def invalid_constant(value):
    raise RequestError("Non-finite JSON number")


def make_handler(engine, instance_id=None):
    instance_id = instance_id or str(uuid.uuid4())
    class Handler(BaseHTTPRequestHandler):
        server_version = "BankML/1.0"

        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def send(self, status, body, content_type="application/json; charset=utf-8"):
            data = json.dumps(body, ensure_ascii=False, allow_nan=False).encode() if not isinstance(body, bytes) else body
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/health":
                return self.send(200, {"service": "bank-ml-analysis", "ready": True, "pid": os.getpid(),
                    "instance_id": instance_id, "scope": "development", "live_ingestion": False,
                    "live_monitor_supported": True, "live_validation_supported": True, "identities": engine.identities})
            if self.path == "/model-info":
                return self.send(200, engine.model_info())
            if self.path == "/monitor/status":
                return self.send(200, live_store.status(instance_id))
            if self.path == "/monitor/recent":
                return self.send(200, live_store.recent(instance_id))
            if match := MONITOR_WINDOW.fullmatch(self.path):
                monitor_id, epoch, asof = match.groups()
                window = live_store.window(instance_id, unquote(monitor_id), int(epoch), asof)
                if window is not None:
                    return self.send(200, window)
                return self.send(404, {"error": {"code": "window_unavailable", "message": "Live window is no longer available"}})
            assets = {"/": "assets/ml-api/index.html", "/example": "assets/ml-api-example.json",
                      "/demo-windows": "assets/ml-api/demo-windows.json"}
            if self.path in assets:
                path = REPO / assets[self.path]
                if path.is_file():
                    return self.send(200, path.read_bytes(), "text/html; charset=utf-8" if self.path == "/" else "application/json; charset=utf-8")
            self.send(404, {"error": {"code": "not_found", "message": "Unknown endpoint"}})

        def do_POST(self):
            if self.path != "/analyze-window":
                return self.send(404, {"error": {"code": "not_found", "message": "Unknown endpoint"}})
            token = self.headers.get(session_binding.HEADER)
            if any((CONTROL / name).exists() for name in ("experiment.lock", "fault-study.lock")) and session_binding.load(token, instance_id) is None:
                return self.send(503, {"error": {"code": "experiment_active", "message": "Finish or pause collection before development replay"}})
            if self.headers.get("Transfer-Encoding"):
                return self.send(400, {"error": {"code": "invalid_request", "message": "Content-Length is required"}})
            try:
                length = int(self.headers.get("Content-Length", "-1"))
            except ValueError:
                length = -1
            if not 0 < length <= MAX_BODY:
                return self.send(413, {"error": {"code": "body_size", "message": "Body must be 1..65536 bytes"}})
            if self.headers.get_content_type() != "application/json":
                return self.send(415, {"error": {"code": "content_type", "message": "Use application/json"}})
            try:
                data = self.rfile.read(length)
                if len(data) != length:
                    raise RequestError("Incomplete request body")
                payload = json.loads(data.decode("utf-8"), object_pairs_hook=unique_object, parse_constant=invalid_constant)
                if any((CONTROL / name).exists() for name in ("experiment.lock", "fault-study.lock")) and session_binding.load(token, instance_id, payload) is None:
                    return self.send(503, {"error": {"code": "experiment_active", "message": "Window is outside the registered live session"}})
                result = engine.analyze(payload)
            except (RequestError, UnicodeError, json.JSONDecodeError) as error:
                return self.send(400, {"error": {"code": "invalid_request", "message": str(error)}})
            except (socket.timeout, TimeoutError):
                return self.send(408, {"error": {"code": "request_timeout", "message": "Request body timed out"}})
            except Exception:
                logging.exception("Window inference failed")
                return self.send(500, {"error": {"code": "inference_error", "message": "Inference failed; inspect the server log"}})
            self.send(200, result)

        def log_message(self, format, *args):
            logging.info("%s %s", self.address_string(), format % args)

    return Handler


def serve(port=18100, instance_id=None):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    engine = FrozenInference()
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(engine, instance_id))
    server.daemon_threads = True
    logging.info("Frozen ML window API ready at http://127.0.0.1:%s", port)
    try:
        server.serve_forever(poll_interval=.25)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
