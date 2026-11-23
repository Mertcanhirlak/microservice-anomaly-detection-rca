"""Fixed, separately owned full-path preparation before capped live capture."""

from collections import Counter
from pathlib import Path

from experiments.engine import Runner, validate
from experiments.fault_study import database_state, EXPECTED_DB
from experiments.protocol import atomic_json, build_plan, load_config

POLICY = {"schema": "bank-live-preconditioning/1.0", "warmup_seconds": 12,
          "duration_seconds": 60, "rate": 2, "max_in_flight": 8,
          "mix": {"transfer": .5, "balance": .25, "history": .25},
          "cpu": "unlimited", "automatic_retry": False,
          "ownership": "separate Runner fixtures, request identities, receipts, reconciliation and cleanup",
          "ordering": "restart, preparation, cleanup and telemetry drain, capped live capture; no intervening app restart"}


def config_for(row):
    return {"schema": "bank-experiment/1.0", "name": f"live-prep-{row['ordinal']:03d}",
            "seed": row["seed"] ^ 0x6543210, "warmup_seconds": POLICY["warmup_seconds"],
            "duration_seconds": POLICY["duration_seconds"], "max_in_flight": POLICY["max_in_flight"],
            "max_dispatch_lag_ms": 250, "arrival_process": "jittered", "mix": dict(POLICY["mix"]),
            "traffic": [{"start_seconds": 0, "end_seconds": POLICY["duration_seconds"], "rps": POLICY["rate"]}],
            "purpose": "live_preconditioning_v1", "partition": "development_only", "fault": None}


def register(path, row):
    from ml_live.validation import hashed
    config = Path(path) / f"preconditioning-{row['ordinal']:03d}.json"
    atomic_json(config, config_for(row))
    require_actions(build_plan(load_config(config)))
    return hashed(config)


def require_actions(rows):
    if {r["action"] for r in rows} != {"transfer", "balance", "history"}:
        raise ValueError("Preparation must exercise transfers, balances and history")
    if {r["sender_ordinal"] for r in rows if r["action"] == "transfer"} != {0, 1}:
        raise ValueError("Preparation must transfer in both directions")


def inspect(run):
    from ml_live.validation import read, lines, hashed
    run = Path(run)
    checked = validate(run)
    manifest = read(run / "manifest.json")
    rows = list(lines(run / "requests.jsonl"))
    require_actions(rows)
    status = dict(Counter(str(r.get("http_status")) for r in rows))
    passed = (checked["integrity_passed"] and checked["quality_passed"] and checked["status"] == "completed"
              and len(rows) == manifest["planned_request_count"]
              and all(r.get("outcome") == "http" and r.get("http_status") == 200 for r in rows)
              and manifest["cleanup"]["passed"] and manifest["reconciliation"]["passed"])
    return {"run_path": str(run), "capture_seal_sha256": hashed(run / "seal.json"), "passed": passed,
            "requests": len(rows), "http_status_counts": status, "base": checked,
            "reconciliation": manifest["reconciliation"], "cleanup": manifest["cleanup"]}


def execute(study, row, state):
    from ml_live.validation import save_state, require
    runner = Runner(Path(study) / f"preconditioning-{row['ordinal']:03d}.json")
    state.update(active_run=str(runner.run), active_phase="preconditioning")
    save_state(study, state)
    print(f"Hazirlik {row['ordinal']}: 72 saniye, 2 istek/sn, CPU kisiti uygulanmiyor.", flush=True)
    capture, _ = runner.run_session()
    result = {"ordinal": row["ordinal"], **inspect(capture)}
    state.setdefault("preconditioning", []).append(result)
    require(database_state() == EXPECTED_DB, "Preparation fixtures/receipts did not return to baseline")
    state.pop("active_run", None)
    state.pop("active_phase", None)
    save_state(study, state)
    require(result["passed"], "Fixed preparation failed; capture preserved without retry or live traffic")
    return result
