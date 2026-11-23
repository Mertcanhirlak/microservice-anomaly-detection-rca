"""Predeclared balanced healthy sessions; lifecycle groups never cross roles."""
import json
import os
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from experiments.engine import Runner, command, http, source_snapshot, stack_snapshot, utc
from experiments.protocol import CONTROL, LOCK, REPO, SERVICES, atomic_json, build_plan, digest, load_config


def design():
    # Each role/rate occurs once after restart and once in a reused lifecycle.
    blocks = [("train_candidate", [1, 4]), ("validation", [4, 10]),
        ("train_candidate", [10, 1]), ("validation", [1, 4]),
        ("train_candidate", [4, 10]), ("validation", [10, 1])]
    rows = []
    for block, (role, rates) in enumerate(blocks, 1):
        for position, rate in enumerate(rates):
            rows.append({"ordinal": len(rows)+1, "block": block, "role": role, "rps": rate,
                "condition": "fresh" if position == 0 else "reused", "seed": 2026102840+len(rows)})
    return rows


def config_for(row, study_name):
    return {"schema": "bank-experiment/1.0", "name": f"repeat-{row['ordinal']:02d}-{row['role']}-{row['rps']}rps",
        "seed": row["seed"], "warmup_seconds": 90, "duration_seconds": 180,
        "max_in_flight": 32, "max_dispatch_lag_ms": 250,
        "mix": {"transfer": .6, "balance": .25, "history": .15},
        "traffic": [{"start_seconds": 0, "end_seconds": 180, "rps": row["rps"]}], "fault": None,
        "partition": row["role"], "purpose": row.get("purpose", "healthy_repeat_drift_v1"),
        "lifecycle_group": study_name+f":block-{row['block']}", "lifecycle_condition": row["condition"]}


def create_study():
    if LOCK.exists() or (CONTROL / "fault-study.lock").exists():
        raise RuntimeError("Another active or interrupted session owns the environment")
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-healthy-repeats")
    path = REPO / "experiments/studies" / name
    path.mkdir(parents=True, exist_ok=False)
    rows = design()
    for row in rows:
        config = config_for(row, name)
        config_path = path / f"session-{row['ordinal']:02d}.json"
        atomic_json(config_path, config)
        row["config_path"] = str(config_path)
        row["plan_sha256"] = digest(build_plan(load_config(config_path)))
    record = {"schema": "bank-healthy-repeats/1.0", "status": "planned", "created_at_utc": utc(),
        "design": rows, "sessions": [], "design_sha256": digest(rows),
        "policy": {"warmup_seconds": 90, "measurement_seconds": 180, "rates_rps": [1, 4, 10],
            "train_sessions": 6, "validation_sessions": 6, "application_lifecycle_groups": 6,
            "traffic_seconds": 3240, "measured_requests_expected": 10800,
            "history_requirement_seconds": 70, "restart": "five application processes at each block, databases/volumes retained",
            "role_assignment": "whole lifecycle block; no process lifecycle shared between training and validation",
            "independence": "separate run accounts/seeds; two sessions per lifecycle correlated; same host/day remains shared",
            "stop": "stop on first failed quality, source/image change, restart or unexpected active lock",
            "failed_sessions": "preserve failures; no automatic retry, omission or continuing a partial batch",
            "model": "same stage-6 algorithm and feature policy; no parameter search using opened pilot tests",
            "test": "no test sessions collected or evaluated in this batch; future separate lifecycle groups required",
            "reserved_healthy_test": {"rates_by_lifecycle": [[1, 4], [4, 10], [10, 1]], "seeds": list(range(2026102900, 2026102906)),
                "condition_order": ["fresh", "reused"], "collect_after_new_models_frozen": True},
            "research_sufficiency_claimed": False}}
    atomic_json(path / "study.json", record)
    return path


def host_context():
    # Point snapshots outside traffic only. Process CPU is cumulative, not utilization.
    script = "$ErrorActionPreference='Stop'; $o=Get-CimInstance Win32_OperatingSystem; $c=Get-CimInstance Win32_Processor; $p=@(Get-Process | Where-Object {$null -ne $_.CPU} | Sort-Object CPU -Descending | Select-Object -First 8 Name,CPU); [pscustomobject]@{logical_processors=($c | Measure-Object NumberOfLogicalProcessors -Sum).Sum; cpu_load_percent=($c | Measure-Object LoadPercentage -Average).Average; free_memory_kib=$o.FreePhysicalMemory; total_memory_kib=$o.TotalVisibleMemorySize; top_processes_cumulative_cpu_seconds=$p} | ConvertTo-Json -Depth 4 -Compress"
    try:
        host = json.loads(command("powershell", "-NoProfile", "-Command", script))
    except Exception as error:
        host = {"available": False, "error": str(error)}
    return {"recorded_at_utc": utc(), "host": host,
        "container_stats": command("docker", "stats", "--no-stream", "--format", "{{json .}}"),
        "stack": stack_snapshot(), "scope": "before/after snapshots only; no continuous background load measurement"}


def ensure_ready():
    deadline = time.monotonic()+90
    while time.monotonic() < deadline:
        try:
            if http("/health")[0] == 200 and http("/api/Auth/giris", body={"tcKimlikNo": "11111111111", "sifre": "12345"})[0] == 200:
                stack_snapshot()
                return
        except Exception:
            pass
        time.sleep(1)
    raise RuntimeError("Applications did not become ready after restart")


def execute_study(path):
    path = Path(path).resolve()
    record = json.loads((path / "study.json").read_text())
    if record["status"] != "planned" or LOCK.exists() or (CONTROL / "fault-study.lock").exists() or digest(record["design"]) != record["design_sha256"]:
        raise ValueError("A new unmodified planned study with no experiment lock is required")
    # Validate every config before starting, including the deliberately extended warm-up.
    for row in record["design"]:
        config = load_config(row["config_path"])
        if config != config_for(row, path.name) or digest(build_plan(config)) != row["plan_sha256"]:
            raise ValueError("Study config differs from its preregistered design")
    record.update(status="running", started_at_utc=utc(), owner_pid=os.getpid())
    record["source"] = source_snapshot(path / "study-sources.zip")
    atomic_json(path / "study.json", record)
    expected_images = None
    try:
        for row in record["design"]:
            if LOCK.exists() or (CONTROL / "fault-study.lock").exists():
                raise RuntimeError("Unexpected experiment lock between study sessions")
            if row["condition"] == "fresh":
                command("docker", "compose", "-f", "compose.microservices.yml", "restart", *sorted(SERVICES))
                ensure_ready()
            before = host_context()
            images = {name: item["image_id"] for name, item in before["stack"].items()}
            if expected_images is not None and images != expected_images:
                raise RuntimeError("Stack images changed within the study")
            expected_images = images
            atomic_json(path / f"context-{row['ordinal']:02d}-before.json", before)
            print(json.dumps({"study": path.name, "starting_session": row["ordinal"], "total": len(record["design"]),
                "role": row["role"], "rps": row["rps"], "condition": row["condition"]}), flush=True)
            run, quality = Runner(row["config_path"]).run_session()
            document = json.loads((run / "manifest.json").read_text())
            after = host_context()
            atomic_json(path / f"context-{row['ordinal']:02d}-after.json", after)
            unchanged = all(before["stack"][name]["started_at"] == after["stack"][name]["started_at"] and
                before["stack"][name]["image_id"] == after["stack"][name]["image_id"] for name in SERVICES)
            item = {**row, "run_path": str(run), "quality_passed": quality["passed"], "status": document["status"],
                "sent_requests": quality["sent_requests"], "generator_drops": quality["generator_drops"],
                "http_status_counts": quality["http_status_counts"], "p95_ms": quality["latency_ms"]["p95"],
                "source_matches_preregistration": document["source"]["fingerprint"] == record["source"]["fingerprint"],
                "application_lifecycle_unchanged_during_run": unchanged}
            record["sessions"].append(item)
            atomic_json(path / "study.json", record)
            print(json.dumps({"completed_session": row["ordinal"], "quality_passed": quality["passed"], "p95_ms": item["p95_ms"]}), flush=True)
            if not quality["passed"] or not unchanged or not item["source_matches_preregistration"]:
                raise RuntimeError("Session quality, lifecycle or source check failed; no automatic retry")
        record["status"] = "completed"
    except BaseException as error:
        record["status"] = "interrupted" if isinstance(error, KeyboardInterrupt) else "failed"
        record["error"] = str(error)
        raise
    finally:
        record["finished_at_utc"] = utc()
        atomic_json(path / "study.json", record)
        print(json.dumps({"study_path": str(path), "status": record["status"], "completed_sessions": len(record["sessions"])}), flush=True)
    return record
