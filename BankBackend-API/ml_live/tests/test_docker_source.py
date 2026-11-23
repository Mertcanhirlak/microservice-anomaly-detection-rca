from http.client import IncompleteRead
import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from ml_live import docker_source


class DockerTransportTests(unittest.TestCase):
    def test_counter_reader_uses_the_selected_compose_project(self):
        for environment, expected in (
            ({}, "mikroservis-ml-services"),
            ({"COMPOSE_PROJECT_NAME": "isolated-bank-test"}, "isolated-bank-test"),
        ):
            with self.subTest(project=expected), patch.dict(docker_source.os.environ, environment, clear=True), \
                    patch.object(docker_source, "docker_get", return_value=[]) as read:
                with self.assertRaisesRegex(ValueError, "Five running Bank services"):
                    docker_source.snapshot_once()
                query = parse_qs(urlsplit(read.call_args.args[0]).query)
                self.assertEqual({"label": ["com.docker.compose.project=" + expected]}, json.loads(query["filters"][0]))

    def test_incomplete_local_http_response_is_retried_with_fresh_data(self):
        complete = {"samples": [{"actual": "observation"}], "generations": {"account": "one"}}
        with patch.object(docker_source, "snapshot_once", side_effect=[IncompleteRead(b""), complete]) as read, \
                patch.object(docker_source.time, "sleep"):
            result = docker_source.snapshot()
        self.assertEqual(2, read.call_count)
        self.assertEqual(1, result["transport_retries"])
        self.assertEqual(complete["samples"], result["samples"])

    def test_persistent_transport_failure_is_bounded_and_not_zero_filled(self):
        with patch.object(docker_source, "snapshot_once", side_effect=IncompleteRead(b"")) as read, \
                patch.object(docker_source.time, "sleep"):
            with self.assertRaises(IncompleteRead):
                docker_source.snapshot()
        self.assertEqual(3, read.call_count)

    def test_schema_failure_is_not_hidden_as_a_transport_retry(self):
        with patch.object(docker_source, "snapshot_once", side_effect=ValueError("schema")) as read, \
                patch.object(docker_source.time, "sleep"):
            with self.assertRaisesRegex(ValueError, "schema"):
                docker_source.snapshot()
        self.assertEqual(1, read.call_count)
