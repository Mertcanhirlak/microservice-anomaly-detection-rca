"""Explicit two-day feature selection; original captures and cohorts stay sealed."""
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import os

import pyarrow as pa
import pyarrow.parquet as pq

from experiments.balanced_completion import completed_selection
from experiments.campaign_processing import admit, verify_processed
from experiments.collection_campaign import BATCH_LOCK, LOCK, file_hash, read, require
from experiments.engine import source_snapshot
from experiments.protocol import REPO, atomic_json, digest
from ml_models.study import utc

ROOT = REPO.parent
COLLECTIONS = REPO / "datasets/collections"
COMPLETION = REPO / "experiments/studies/20261101T154614Z-collection-balanced-healthy-completion-726544c1"
DAY2 = REPO / "experiments/studies/20261102T064638Z-collection-balanced-healthy-c85c882e"
DAY1_DATA = COLLECTIONS / "20261101T090704Z-collection-balanced-healthy-df8802e2-completed-r1"
DAY2_DATA = COLLECTIONS / DAY2.name
DEFAULT_INPUTS = COLLECTIONS / "20261102-balanced-two-day-r2"
KEYS = ("session_id", "service", "window_index", "asof_unix_ns")
ADDITIONS = {"ml_models/two_day_inputs.py", "ml_models/two_day_study.py",
    "ml_models/two_day_protocol.json", "scripts/two_day_study.py", "ml_models/tests/test_two_day.py"}


def identity(row):
    return tuple(row[k] for k in KEYS)


def confined(path, parent):
    path, parent = Path(path).resolve(), Path(parent).resolve()
    require(path.is_relative_to(parent) and path != parent, "Path escapes the intended output root")
    return path


@contextmanager
def owner(operation, output):
    require(not LOCK.exists() and not BATCH_LOCK.exists(), "An experiment/offline batch owns the environment")
    record = {"kind": "two-day-study", "phase": operation, "pid": os.getpid(),
        "output_path": str(Path(output).resolve()), "started_at_utc": utc()}
    BATCH_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with BATCH_LOCK.open("x", encoding="utf-8") as stream:
        json.dump(record, stream)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        require(not LOCK.exists(), "A measurement acquired the environment concurrently")
        yield
    finally:
        require(read(BATCH_LOCK) == record, "Offline batch ownership changed")
        BATCH_LOCK.unlink()


def finish(path, record):
    record["outputs_sha256"] = {p.relative_to(path).as_posix(): file_hash(p)
        for p in path.rglob("*") if p.is_file() and p.name not in {"manifest.json", "seal.json"}}
    atomic_json(path / "manifest.json", record)
    atomic_json(path / "seal.json", {"manifest_sha256": file_hash(path / "manifest.json")})


def verify_files(path, schema, status):
    path = Path(path).resolve()
    record = read(path / "manifest.json")
    require(record["schema"] == schema and record["status"] == status, "Artifact is incomplete or has the wrong schema")
    require(file_hash(path / "manifest.json") == read(path / "seal.json")["manifest_sha256"], "Manifest checksum mismatch")
    for name, expected in record["outputs_sha256"].items():
        require(file_hash(confined(path / name, path)) == expected, "Artifact checksum mismatch: " + name)
    return record


def verify_bindings(bindings):
    for name, expected in bindings.items():
        require(file_hash(confined(ROOT / name, ROOT)) == expected, "Bound source artifact changed: " + name)


def validate_selection(rows):
    require(len(rows) == 48 and len({r["session_id"] for r in rows}) == 48, "Exactly 48 distinct accepted sessions are required")
    groups = defaultdict(list)
    for row in rows:
        require(row["day"] in (1, 2) and row["partition"] in {"train", "validation"}, "Unexpected day or model role")
        require(row["healthy"] and row["source"] == "bank", "Fault/external data cannot enter healthy inputs")
        require(row["actual_date_istanbul"] == f"2026-11-0{row['day']}", "Actual date does not match this registered two-day selection")
        groups[row["split_group"]].append(row)
    require(Counter((r["day"], r["partition"]) for r in rows) == Counter({(d, p): 12 for d in (1, 2) for p in ("train", "validation")}), "Daily train/validation counts differ")
    require(len(groups) == 24 and all(len(rs) == 2 and len({(r["day"], r["partition"]) for r in rs}) == 1 and
        {r["condition"] for r in rs} == {"fresh", "continuing"} for rs in groups.values()), "Incomplete or cross-role process group")
    by_day = {d: {(r["partition"], r["traffic"], r["mix"]): r["condition"] for r in rows if r["day"] == d} for d in (1, 2)}
    require(len(by_day[1]) == 24 and by_day[1].keys() == by_day[2].keys() and
        all(by_day[1][k] != by_day[2][k] for k in by_day[1]), "Daily cell coverage/counterbalancing differs")


def merge_graphs(graphs, approved):
    sessions, edges = [], {}
    for graph in graphs:
        require({r["session_id"] for r in graph["sessions"]} <= approved, "Held-out data entered a training graph")
        sessions.extend(graph["sessions"])
        for row in graph["edges"]:
            key = row["dataset"], row["caller"], row["callee"]
            if key not in edges:
                edges[key] = dict(row)
            else:
                current = edges[key]
                current["span_links"] += row["span_links"]
                current["first_unix_ns"] = min(current["first_unix_ns"], row["first_unix_ns"])
                current["last_unix_ns"] = max(current["last_unix_ns"], row["last_unix_ns"])
    require(len(sessions) == len(approved) and {r["session_id"] for r in sessions} == approved, "Training graph inventory differs")
    return {"sessions": sessions, "edges": [edges[k] for k in sorted(edges)], "source": "Explicit selected healthy training sessions only"}


def verify_tables(path, selection, names, services):
    windows = pq.read_table(path / "windows.parquet").to_pylist()
    # Integrity checks must not materialize held-out numeric X during fitting.
    matrix = pq.read_table(path / "bank-matrix.parquet", columns=list(KEYS)).to_pylist()
    roster = {r["session_id"]: r for r in selection}
    index = {identity(w): w for w in windows}
    require(len(index) == len(windows) == len(matrix) and set(index) == {identity(r) for r in matrix}, "Duplicate/missing matrix-window keys")
    require(set(pq.ParquetFile(path / "bank-matrix.parquet").schema_arrow.names) == set(KEYS) | set(names), "Numeric feature allowlist changed")
    counts = Counter()
    for row in matrix:
        window = index[identity(row)]
        require(row["session_id"] in roster and row["service"] in services, "Foreign session/service in input matrix")
        require(window["partition"] == roster[row["session_id"]]["partition"], "Window crossed its original session role")
        require(window["maximum_used_unix_ns"] is None or window["maximum_used_unix_ns"] <= window["asof_unix_ns"], "Future observation in combined inputs")
        require(not window["eligible_for_bank_fitting"] or window["partition"] == "train", "Validation entered fitting")
        counts[(row["session_id"], row["service"]) ] += 1
    require(set(counts) == {(sid, s) for sid in roster for s in services} and set(counts.values()) == {30}, "Incomplete session/service window accounting")
    return {"windows": len(windows), "scoring_eligible": sum(w["eligible_for_bank_scoring"] for w in windows),
        "fitting_eligible": sum(w["eligible_for_bank_fitting"] for w in windows)}


def prepare_inputs(output=DEFAULT_INPUTS):
    output = confined(output, COLLECTIONS)
    require(not output.exists(), "Input output already exists; verify it instead of overwriting")
    require(not LOCK.exists() and not BATCH_LOCK.exists(), "Environment is owned")
    # Legacy admission requires an idle environment; acquire our offline lock
    # after admission, then bind/check immutable inputs again before publishing.
    entries1, rows1, bridge = completed_selection(COMPLETION)
    entries2, rows2, duplicates = admit([DAY2])
    with owner("prepare_two_day_inputs", output):
        require(not duplicates, "Day-2 workload duplication")
        plan1, plan2 = read(COMPLETION / "campaign.json"), read(DAY2 / "campaign.json")
        require(plan1["source"]["files_sha256"] == plan2["source"]["files_sha256"] and plan1["runtime"] == plan2["runtime"], "Day-2 source/runtime differs from reviewed completion")
        require(read(COMPLETION / "state.json")["stack_images"] == read(DAY2 / "state.json")["stack_images"], "Runtime image cohort differs")
        checks = [verify_processed(p) for p in (DAY1_DATA, DAY2_DATA)]
        require(read(DAY1_DATA / "processing.json")["cohort_bridge"] == bridge, "Day-one bridge changed")
        roster, bindings, graphs, windows, matrices, workloads = [], {}, [], [], [], set()
        for day, rows, parent in ((1, rows1, DAY1_DATA), (2, rows2, DAY2_DATA)):
            feature = read(parent / "features/manifest.json")
            if day == 1:
                policy = feature["policy"]
            require(feature["policy"] == policy, "Feature policy differs between days")
            infos = {r["session_id"]: r for r in read(parent / "prepared/manifest.json")["sessions"]}
            require({r["run_path"] for r in rows} == set(read(parent / "processing.json")["selected_runs"]), "Parent prepared selection differs")
            for row in rows:
                run = Path(row["run_path"])
                doc = read(run / "manifest.json")
                sid = "bank:" + doc["run_id"]
                info = infos[sid]
                value = file_hash(run / "request-plan.jsonl")
                require(value not in workloads, "Duplicate workload in the two-day selection")
                workloads.add(value)
                role = "train" if row["role"] == "train_candidate" else row["role"]
                require(info["source_path"] == str(run) and info["role"] == row["role"] and not doc["config"]["fault"], "Prepared/capture identity or healthy role differs")
                roster.append({"session_id": sid, "source": "bank", "day": day, "partition": role,
                    "run_path": str(run), "split_group": info["split_group"], "healthy": True,
                    "condition": row["condition"], "traffic": row["traffic_pattern"], "mix": row["mix_name"],
                    "actual_date_istanbul": datetime.fromisoformat(doc["created_at_utc"]).astimezone(timezone(timedelta(hours=3))).date().isoformat(),
                    "start_unix_ns": info["start_unix_ns"], "end_unix_ns": info["end_unix_ns"]})
                for name in ("manifest.json", "seal.json", "checksums.json", "quality.json"):
                    bindings[(run / name).relative_to(ROOT).as_posix()] = file_hash(run / name)
            for name in ("processing.json", "processing-seal.json", "prepared/manifest.json", "features/manifest.json", "features/windows.parquet", "features/bank-matrix.parquet", "features/training-topology.json"):
                bindings[(parent / name).relative_to(ROOT).as_posix()] = file_hash(parent / name)
            graphs.append(read(parent / "features/training-topology.json"))
            windows.append(pq.read_table(parent / "features/windows.parquet"))
            matrices.append(pq.read_table(parent / "features/bank-matrix.parquet"))
        for entry in entries1 + entries2:
            for name in ("campaign.json", "state.json", "plan-seal.json", "state-seal.json"):
                p = Path(entry["path"]) / name
                bindings[p.relative_to(ROOT).as_posix()] = file_hash(p)
        validate_selection(roster)
        output.mkdir(parents=True, exist_ok=False)
        record = {"schema": "bank-two-day-inputs/1.0", "status": "preparing", "created_at_utc": utc(),
            "policy": policy, "parent_checks": checks, "model_fitted": False, "labels_used_as_features": False}
        atomic_json(output / "manifest.json", record)
        try:
            snapshot = source_snapshot(output / "source-snapshot.zip")
            old = plan1["source"]["files_sha256"]
            require(all(snapshot["files_sha256"].get(n) == h for n, h in old.items()), "A previously measured source file changed")
            require(set(snapshot["files_sha256"]) - set(old) <= ADDITIONS, "Unreviewed source additions in two-day preparation")
            atomic_json(output / "source-bindings.json", {"files_sha256": bindings, "day_one_completion_bridge": bridge,
                "campaigns": entries1 + entries2, "offline_source": snapshot,
                "offline_added_files": sorted(set(snapshot["files_sha256"]) - set(old)), "general_cohort_rule_relaxed": False})
            atomic_json(output / "selection.json", {"sessions": roster, "random_window_split": False, "roles_changed": False})
            pq.write_table(pa.concat_tables(windows), output / "windows.parquet", compression="zstd")
            pq.write_table(pa.concat_tables(matrices), output / "bank-matrix.parquet", compression="zstd")
            approved = {r["session_id"] for r in roster if r["partition"] == "train"}
            atomic_json(output / "training-topology-joint.json", merge_graphs(graphs, approved))
            atomic_json(output / "training-topology-cross_day.json", graphs[0])
            record["counts"] = verify_tables(output, roster, policy["bank_candidate_features"], policy["bank_services"])
            verify_bindings(bindings)
            record.update(status="completed", finished_at_utc=utc(), sessions=48, process_groups=24)
            finish(output, record)
        except BaseException as error:
            record.update(status="failed", error=str(error))
            atomic_json(output / "manifest.json", record)
            raise
    return verify_inputs(output)


def verify_inputs(path):
    path = Path(path).resolve()
    record = verify_files(path, "bank-two-day-inputs/1.0", "completed")
    roster = read(path / "selection.json")["sessions"]
    validate_selection(roster)
    verify_bindings(read(path / "source-bindings.json")["files_sha256"])
    counts = verify_tables(path, roster, record["policy"]["bank_candidate_features"], record["policy"]["bank_services"])
    require(counts == record["counts"], "Combined row accounting changed")
    for mode, days in (("joint", {1, 2}), ("cross_day", {1})):
        approved = {r["session_id"] for r in roster if r["partition"] == "train" and r["day"] in days}
        graph = read(path / f"training-topology-{mode}.json")
        require(len(graph["sessions"]) == len(approved) and {r["session_id"] for r in graph["sessions"]} == approved, "Graph crosses registered fitting days/roles")
    return {"passed": True, "input_path": str(path), "sessions": 48, "process_groups": 24, **counts}
