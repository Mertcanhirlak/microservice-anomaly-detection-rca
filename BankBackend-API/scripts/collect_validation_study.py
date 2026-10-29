"""New disjoint validation/test sessions; roles and fault schedule fixed before collection."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.engine import Runner, utc
from experiments.protocol import LOCK, REPO, atomic_json

if LOCK.exists():
    raise SystemExit("An active or interrupted session owns the environment")
study = REPO / "experiments/studies" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-validation")
study.mkdir(parents=True, exist_ok=False)
design = [
    {"name": "validation-healthy", "role": "validation", "seed": 2026102820, "fault": None},
    {"name": "test-healthy", "role": "test", "seed": 2026102821, "fault": None},
    {"name": "test-account-delay", "role": "test", "seed": 2026102822,
        "fault": {"target": "bank-account", "kind": "delay", "delay_ms": 700, "start_seconds": 40, "duration_seconds": 30}},
    {"name": "test-transfer-error", "role": "test", "seed": 2026102823,
        "fault": {"target": "bank-transfer", "kind": "error", "start_seconds": 40, "duration_seconds": 30}}
]
record = {"schema": "bank-validation-study/1.0", "status": "running", "created_at_utc": utc(), "design": design,
    "policy": {"rps": 4, "warmup_seconds": 20, "duration_seconds": 120,
        "models_fitted": False, "future_test_windows_never_used_for_tuning": True}, "sessions": []}
atomic_json(study / "study.json", record)
try:
    for item in design:
        config = {"schema": "bank-experiment/1.0", "name": item["name"], "seed": item["seed"],
            "warmup_seconds": 20, "duration_seconds": 120, "max_in_flight": 16, "max_dispatch_lag_ms": 250,
            "mix": {"transfer": .6, "balance": .25, "history": .15},
            "traffic": [{"start_seconds": 0, "end_seconds": 120, "rps": 4}], "fault": item["fault"],
            "purpose": "independent_validation_test", "partition": item["role"]}
        path = study / (item["name"]+".json")
        atomic_json(path, config)
        run, quality = Runner(path).run_session()
        record["sessions"].append({"name": item["name"], "role": item["role"], "run_path": str(run),
            "quality_passed": quality["passed"], "sent_requests": quality["sent_requests"],
            "generator_drops": quality["generator_drops"], "http_status_counts": quality["http_status_counts"],
            "errors": quality["errors"]})
        atomic_json(study / "study.json", record)
        if not quality["passed"]:
            raise RuntimeError("Session failed quality; no later sessions were collected")
    record["status"] = "completed"
except BaseException as error:
    record["status"] = "interrupted" if isinstance(error, KeyboardInterrupt) else "failed"
    record["error"] = str(error)
    raise
finally:
    record["finished_at_utc"] = utc()
    atomic_json(study / "study.json", record)
    print(json.dumps({"study_path": str(study), "status": record["status"]}), flush=True)
