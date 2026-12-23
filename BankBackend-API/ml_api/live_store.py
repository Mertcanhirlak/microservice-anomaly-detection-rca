"""Read the live bridge's bounded status/cache without scanning its event log."""

import json
import time

from experiments.protocol import REPO
from ml_models.v2_training import process_alive

STATE = REPO.parent / "tmp/ml-live"


def read_cache(name, max_bytes=1024 * 1024):
    path = STATE / name
    try:
        if path.stat().st_size > max_bytes:
            return {}
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if type(value) is dict else {}
    except (OSError, ValueError):
        return {}


def status(instance_id):
    value = read_cache("status.json")
    if not value:
        return {"status": "not_started", "active": False, "connected_to_this_api": False}
    try:
        age = (time.time_ns() - int(value.get("heartbeat_unix_ns", "0"))) / 1e9
    except (ValueError, TypeError):
        return {"status": "invalid_cache", "active": False, "connected_to_this_api": False}
    connected = value.get("api_instance_id") == instance_id
    active = value.get("status") in {"starting", "warming", "running"} and 0 <= age <= 8
    active = active and connected and type(value.get("pid")) is int and process_alive(value["pid"])
    return {**value, "active": bool(active), "connected_to_this_api": connected, "heartbeat_age_seconds": age}


def recent(instance_id):
    current = status(instance_id)
    value = read_cache("recent.json")
    if not current.get("connected_to_this_api") or value.get("instance_id") != current.get("instance_id"):
        return {"status": current, "latest": None, "recent": []}
    return {**value, "status": current}


def window(instance_id, monitor_id, epoch, asof):
    current = status(instance_id)
    if not current.get("connected_to_this_api") or current.get("instance_id") != monitor_id:
        return None
    cache = read_cache("windows.json", max_bytes=4 * 1024 * 1024)
    windows = cache.get("windows")
    if cache.get("instance_id") != monitor_id or not isinstance(windows, list):
        return None
    return next((item for item in windows
                 if item["epoch"] == epoch and item["response"]["asof_unix_ns"] == asof), None)
