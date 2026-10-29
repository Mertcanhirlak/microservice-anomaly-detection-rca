"""Bounded load calibration followed by a first healthy training-candidate batch."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.engine import Runner, utc
from experiments.protocol import LOCK, REPO, atomic_json

if LOCK.exists():
    raise SystemExit("Another experiment owns the environment")
study = REPO / "experiments/studies" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-healthy")
study.mkdir(parents=True, exist_ok=False)
record = {"schema": "bank-healthy-study/1.0", "created_at_utc": utc(), "status": "running",
    "policy": {"probe_rates_rps": [1, 4, 10, 20], "probe_seconds": 30, "probe_p95_limit_ms": 1000,
        "healthy_seconds": 180, "selection": "lowest, interior, and at most half the highest accepted probe rate",
        "capacity_claim": "Observed accepted range only; no saturation/maximum capacity claim",
        "partition": "train_candidate", "validation_and_test": "New independent sessions required; none assigned from these runs"},
    "calibration": [], "healthy": [], "sufficient_for_final_training": False}
atomic_json(study / "study.json", record)

def collect(name, rate, duration, seed, purpose):
    config = {"schema": "bank-experiment/1.0", "name": name, "seed": seed,
        "warmup_seconds": 20, "duration_seconds": duration, "max_in_flight": 32,
        "max_dispatch_lag_ms": 250, "mix": {"transfer": .6, "balance": .25, "history": .15},
        "traffic": [{"start_seconds": 0, "end_seconds": duration, "rps": rate}], "fault": None,
        "purpose": purpose, "partition": "development_only" if purpose == "capacity_probe" else "train_candidate"}
    path = study / (name+".json")
    atomic_json(path, config)
    run, result = Runner(path).run_session()
    return {"run_path": str(run), "rps": rate, "seed": seed, "quality_passed": result["passed"],
        "p95_ms": result["latency_ms"]["p95"], "requests": result["sent_requests"],
        "generator_drops": result["generator_drops"], "errors": result["errors"]}

try:
    accepted = []
    for index, rate in enumerate(record["policy"]["probe_rates_rps"]):
        result = collect("capacity-"+str(rate)+"rps", rate, 30, 2026102800+index, "capacity_probe")
        result["operationally_accepted"] = result["quality_passed"] and result["p95_ms"] <= 1000
        record["calibration"].append(result)
        atomic_json(study / "study.json", record)
        if not result["operationally_accepted"]:
            break
        accepted.append(rate)
    if not accepted:
        raise RuntimeError("Even the baseline probe failed; no healthy batch collected")
    ceiling = max(accepted)
    high = max((rate for rate in accepted if rate <= ceiling/2), default=min(accepted))
    middle = max((rate for rate in accepted if rate < high), default=min(accepted))
    levels = sorted(set([min(accepted), middle, high]))
    record["selected_rates_rps"] = levels
    record["highest_accepted_probe_rps"] = ceiling
    atomic_json(study / "study.json", record)
    print(json.dumps({"study": str(study), "selected_rates_rps": levels}), flush=True)
    for index, rate in enumerate(levels):
        result = collect("healthy-"+str(rate)+"rps", rate, 180, 2026102810+index, "healthy_training_candidate")
        record["healthy"].append(result)
        atomic_json(study / "study.json", record)
        if not result["quality_passed"]:
            raise RuntimeError("A healthy session failed quality; study stopped")
    record["status"] = "completed"
except BaseException as error:
    record["status"] = "interrupted" if isinstance(error, KeyboardInterrupt) else "failed"
    record["error"] = str(error)
    raise
finally:
    record["finished_at_utc"] = utc()
    atomic_json(study / "study.json", record)
    print(json.dumps({"study_path": str(study), "status": record["status"]}), flush=True)
