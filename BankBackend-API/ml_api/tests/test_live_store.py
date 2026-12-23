import time
import unittest
from unittest.mock import patch

from ml_api import live_store


class LiveStoreTests(unittest.TestCase):
    def status(self, **changes):
        return {"status": "running", "pid": 123, "instance_id": "monitor", "api_instance_id": "api",
                "heartbeat_unix_ns": str(time.time_ns()), **changes}

    def test_stale_or_wrong_api_status_is_not_live(self):
        for value in (self.status(heartbeat_unix_ns="1"), self.status(api_instance_id="another-api")):
            with patch.object(live_store, "read_cache", return_value=value), patch.object(live_store, "process_alive") as alive:
                self.assertFalse(live_store.status("api")["active"])
                alive.assert_not_called()

    def test_dead_worker_is_not_marked_live(self):
        with patch.object(live_store, "read_cache", return_value=self.status()), patch.object(live_store, "process_alive", return_value=False):
            self.assertFalse(live_store.status("api")["active"])

    def test_previous_run_cache_is_not_shown_as_current(self):
        def cache(name):
            return self.status() if name == "status.json" else {"instance_id": "old-monitor", "latest": {"stale": True}}
        with patch.object(live_store, "read_cache", side_effect=cache), patch.object(live_store, "process_alive", return_value=True):
            self.assertIsNone(live_store.recent("api")["latest"])

    def test_damaged_heartbeat_is_handled(self):
        with patch.object(live_store, "read_cache", return_value=self.status(heartbeat_unix_ns="broken")):
            self.assertEqual("invalid_cache", live_store.status("api")["status"])

    def test_history_selects_exact_window_from_current_monitor(self):
        earlier = {"epoch": 1, "response": {"asof_unix_ns": "10000000000", "window_index": 0}}
        later = {"epoch": 2, "response": {"asof_unix_ns": "30000000000", "window_index": 0}}

        def cache(name, **_):
            if name == "status.json":
                return self.status(status="completed_budget")
            return {"instance_id": "monitor", "windows": [later, earlier]}

        with patch.object(live_store, "read_cache", side_effect=cache):
            self.assertEqual(earlier, live_store.window("api", "monitor", 1, "10000000000"))
            self.assertIsNone(live_store.window("api", "monitor", 2, "10000000000"))
            self.assertIsNone(live_store.window("api", "old-monitor", 1, "10000000000"))
            self.assertIsNone(live_store.window("another-api", "monitor", 1, "10000000000"))
