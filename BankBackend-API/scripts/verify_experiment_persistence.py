"""Explicit restart test, only when no experiment is active. Does not delete data."""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.engine import command, http, stack_snapshot, utc, validate
from experiments.protocol import ARCHIVE, LOCK, REPO, atomic_json

parser = argparse.ArgumentParser()
parser.add_argument("--run", type=Path, action="append", required=True)
args = parser.parse_args()
if LOCK.exists():
    raise SystemExit("An experiment owns the stack; restart test refused")
prefixes = []
for path in ARCHIVE.glob("*/*.jsonl"):
    data = path.read_bytes()
    prefixes.append({"path": str(path.relative_to(ARCHIVE)), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
before = stack_snapshot()
command("docker", "compose", "-f", "compose.microservices.yml", "restart", "otel-collector", "jaeger")
deadline = time.monotonic()+45
while True:
    try:
        if http("/api/v3/services", base="http://127.0.0.1:16686")[0] == 200:
            break
    except OSError:
        pass
    if time.monotonic() >= deadline:
        raise RuntimeError("Jaeger did not restart")
    time.sleep(.5)
after = stack_snapshot()
for item in prefixes:
    data = (ARCHIVE / item["path"]).read_bytes()[:item["bytes"]]
    item["prefix_preserved"] = len(data) == item["bytes"] and hashlib.sha256(data).hexdigest() == item["sha256"]
with patch("experiments.engine.http", side_effect=AssertionError("Offline validation must not use HTTP")):
    runs = [{"run_path": str(run.resolve()), **validate(run)} for run in args.run]
result = {"recorded_at_utc": utc(), "prefixes": prefixes, "offline_validation_after_restart": runs,
    "restart_confirmed": {name: before[name]["started_at"] != after[name]["started_at"] for name in ("otel-collector", "jaeger")}}
result["passed"] = bool(prefixes) and all(item["prefix_preserved"] for item in prefixes) and all(result["restart_confirmed"].values()) and all(run["integrity_passed"] and run["quality_passed"] for run in runs)
destination = REPO.parent / "validation/experiment-pipeline/persistence.json"
atomic_json(destination, result)
print(json.dumps({"passed": result["passed"], "source_files": len(prefixes), "runs": len(runs), "evidence": str(destination)}))
raise SystemExit(0 if result["passed"] else 2)
