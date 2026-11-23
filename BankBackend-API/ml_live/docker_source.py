"""Read-only CPU snapshots in a separate, terminable process."""

import json
from http.client import IncompleteRead, RemoteDisconnected
import os
import sys
import time
from urllib.parse import urlencode

from experiments.cpu_counter_pilot import counter_point
from experiments.cpu_quota import docker_get, parent_process
from experiments.protocol import SERVICES


def snapshot_once():
    project = os.environ.get("COMPOSE_PROJECT_NAME") or "mikroservis-ml-services"
    query = urlencode({"filters": json.dumps({"label": [f"com.docker.compose.project={project}"]})})
    containers = docker_get("/containers/json?" + query)
    selected = {r["Labels"].get("com.docker.compose.service"): r["Id"] for r in containers
                if r.get("Labels", {}).get("com.docker.compose.service") in SERVICES and r.get("State") == "running"}
    if set(selected) != SERVICES:
        raise ValueError("Five running Bank services required")
    generations = {}
    for service, identifier in selected.items():
        state = docker_get(f"/containers/{identifier}/json")["State"]
        if not state["Running"]:
            raise ValueError("Application stopped during snapshot")
        generations[service] = identifier + ":" + state["StartedAt"]
    return {"observed_unix_ns": time.time_ns(), "generations": generations,
            "samples": [counter_point(item) for item in sorted(selected.items())]}


def snapshot():
    # A fresh read is safe: this worker never mutates Docker state. Keep schema
    # errors visible, and do not manufacture zero counters after transport loss.
    for attempt in range(3):
        try:
            return {**snapshot_once(), "transport_retries": attempt}
        except (IncompleteRead, RemoteDisconnected, OSError, json.JSONDecodeError):
            if attempt == 2:
                raise
            time.sleep(.05 * (attempt + 1))


def main(parent):
    with parent_process(parent) as alive:
        while alive():
            started = time.monotonic()
            try:
                value = snapshot()
            except Exception as error:
                value = {"observed_unix_ns": time.time_ns(), "error": type(error).__name__ + ": " + str(error)[:200]}
            print(json.dumps(value), flush=True)
            while alive() and time.monotonic() - started < 2:
                time.sleep(.1)


if __name__ == "__main__":
    main(int(sys.argv[1]))
