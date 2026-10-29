import hashlib
import json
import math
import sqlite3
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

import pyarrow as pa
import pyarrow.dataset as ds
import pyarrow.parquet as pq

from experiments.protocol import REPO, atomic_json
from ml_data.prepare import TableWriter, sha256, verify_prepared
from ml_data.windowing import EventBins, NS, session_windows

KEYS = [("session_id", pa.string()), ("service", pa.string()), ("window_index", pa.int32()), ("asof_unix_ns", pa.int64())]
WINDOWS = pa.schema(KEYS+[("window_start_unix_ns", pa.int64()), ("source", pa.string()), ("dataset", pa.string()),
    ("partition", pa.string()), ("history_ready", pa.bool_()), ("eligible_for_bank_scoring", pa.bool_()),
    ("eligible_for_bank_fitting", pa.bool_()), ("in_training_healthy_interval", pa.bool_()),
    ("eligible_for_unsupervised_fitting", pa.bool_()), ("maximum_used_unix_ns", pa.int64()), ("quality_json", pa.string())])
FEATURES = pa.schema(KEYS+[("feature", pa.string()), ("value", pa.float64()), ("unit", pa.string()),
    ("observed", pa.bool_()), ("observations", pa.int64()), ("last_used_unix_ns", pa.int64()), ("missing_reason", pa.string())])


def check_partitions(sessions):
    identities, groups = set(), defaultdict(set)
    for info in sessions:
        if info["session_id"] in identities:
            raise ValueError("Duplicate session identity")
        identities.add(info["session_id"])
        role = "train" if info["role"] == "train_candidate" else info["role"]
        if role in {"train", "validation", "test"}:
            groups[info["split_group"]].add(role)
    if any(len(roles) > 1 for roles in groups.values()):
        raise ValueError("A split group crosses roles")
    for source in {row["dataset"] for row in sessions}:
        active = sorted((row for row in sessions if row["dataset"] == source and row["role"] in
            {"train_candidate", "train", "validation", "test"}), key=lambda row: row["start_unix_ns"])
        for index, a in enumerate(active):
            for b in active[index+1:]:
                if b["start_unix_ns"] >= a["end_unix_ns"]:
                    break
                role_a = "train" if a["role"] == "train_candidate" else a["role"]
                role_b = "train" if b["role"] == "train_candidate" else b["role"]
                if role_a != role_b:
                    raise ValueError("Overlapping sessions cross roles")


def training_end(info, incident):
    if info["role"] not in {"train", "train_candidate"}:
        return None
    if info["source"] == "bank":
        if not incident.get("healthy_control") or info.get("config", {}).get("fault"):
            raise ValueError("Bank fitting requires a healthy training session")
        return info["end_unix_ns"]
    return min(info["end_unix_ns"], incident["inject_start_unix_ns"])


def rows_for(dataset, session_id):
    for batch in dataset.scanner(filter=ds.field("session_id") == session_id, batch_size=8192).to_batches():
        yield from batch.to_pylist()


def feature_unit(name):
    plain = name.removeprefix("history_")
    if plain.startswith("native."):
        return None
    if plain == "memory_bytes":
        return "By"
    if plain in {"request_rate", "trace_server_rate"}:
        return "1/s"
    return "s" if "seconds" in plain else "1"


def build_features(prepared, output, policy_path=None):
    prepared, output = Path(prepared).resolve(), Path(output).resolve()
    policy_path = policy_path or Path(__file__).with_name("feature_policy.json")
    policy = json.loads(Path(policy_path).read_text())
    if output.exists() or output.is_relative_to(prepared) or prepared.is_relative_to(output) or any(
        output.is_relative_to(root) for root in (REPO / "experiments", REPO.parent / "research")):
        raise ValueError("A new output outside the prepared dataset is required")
    if policy["history_seconds"] % policy["window_seconds"]:
        raise ValueError("History must contain whole windows")
    checked = verify_prepared(prepared)
    source = json.loads((prepared / "manifest.json").read_text())
    if source["schema"] != "telemetry-common/1.1":
        raise ValueError("Feature generation needs preserved instrumentation scopes (common 1.1)")
    incidents = {row["session_id"]: row for row in (json.loads(line) for line in (prepared / "incidents.jsonl").read_text().splitlines())}
    source_quality = json.loads((prepared / "quality.json").read_text())
    if source_quality["duplicate_span_identities_retained"]:
        raise ValueError("Resolve duplicate span identities before generating features")
    check_partitions(source["sessions"])
    source_contents = {"ml_data/"+name: Path(__file__).with_name(name).read_bytes()
        for name in ("features.py", "windowing.py", "feature_policy.json")}
    source_contents["ml_data/feature_policy.json"] = Path(policy_path).read_bytes()
    output.mkdir(parents=True)
    record = {"schema": policy["schema"], "status": "preparing", "prepared_path": str(prepared),
        "prepared_manifest_sha256": sha256(prepared / "manifest.json"), "policy": policy,
        "policy_sha256": sha256(Path(policy_path)), "model_fitted": False, "sessions": []}
    record["source_sha256"] = {name: hashlib.sha256(data).hexdigest() for name, data in source_contents.items()}
    atomic_json(output / "manifest.json", record)
    matrix_schema = pa.schema(KEYS+[(name, pa.float64()) for name in policy["bank_candidate_features"]])
    writers = [TableWriter(output / "features.parquet", FEATURES), TableWriter(output / "windows.parquet", WINDOWS),
        TableWriter(output / "bank-matrix.parquet", matrix_schema)]
    database = output / "training-index.sqlite"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE spans(session TEXT, dataset TEXT, trace TEXT, span TEXT, parent TEXT, service TEXT, start INTEGER, end INTEGER)")
    graph_sessions, evaluation, readiness = [], [], defaultdict(Counter)
    metrics = ds.dataset(prepared / "metrics.parquet", format="parquet")
    spans = ds.dataset(prepared / "spans.parquet", format="parquet")
    services_by_session = {row["session_id"]: row["metric_services"] for row in source_quality["sessions"]}
    try:
        for info in source["sessions"]:
            incident = incidents[info["session_id"]]
            end = training_end(info, incident)
            bins = EventBins(info["start_unix_ns"], info["source"], policy)
            metric_rows = rows_for(metrics, info["session_id"])
            if info["source"] == "bank":
                # Bank sessions are small; sort per timestamp before stateful deltas.
                metric_rows = sorted(metric_rows, key=lambda row: row["timestamp_unix_ns"])
            for row in metric_rows:
                bins.metric(row)
            pending = []
            for row in rows_for(spans, info["session_id"]):
                bins.span(row)
                closed = row["start_unix_ns"]+row["duration_ns"] if row["duration_ns"] is not None else None
                if end is not None and closed is not None and info["start_unix_ns"] <= row["start_unix_ns"] and closed < end:
                    pending.append((info["session_id"], info["dataset"], row["trace_id"], row["span_id"], row["parent_span_id"], row["service"], row["start_unix_ns"], closed))
                    if len(pending) >= 8192:
                        connection.executemany("INSERT INTO spans VALUES(?,?,?,?,?,?,?,?)", pending)
                        pending.clear()
            if pending:
                connection.executemany("INSERT INTO spans VALUES(?,?,?,?,?,?,?,?)", pending)
            connection.commit()
            if end is not None:
                graph_sessions.append({"session_id": info["session_id"], "dataset": info["dataset"], "training_end_unix_ns": end})
            role = "train" if info["role"] == "train_candidate" else info["role"]
            services = policy["bank_services"] if info["source"] == "bank" else services_by_session[info["session_id"]]
            capture = info["start_unix_ns"]-info.get("config", {}).get("warmup_seconds", 0)*NS
            counts = Counter()
            for window in session_windows(info, bins, services, capture, policy):
                key = {name: window[name] for name, _ in KEYS}
                asof = window["asof_unix_ns"]
                # Training never uses the fault interval, including an exact onset boundary.
                healthy_interval = end is not None and asof < end
                fitting = window["eligible_for_bank_scoring"] and healthy_interval
                native_fitting = info["source"] != "bank" and healthy_interval and window["history_ready"] and any(
                    value is not None for name, value in window["values"].items() if name.startswith("native."))
                quality = window["quality"]
                used = []
                names = (set(policy["bank_candidate_features"]) | {"trace_latency_p95_seconds", "trace_server_rate", "trace_status_coverage", "histogram_latency_p95_seconds"}) if info["source"] == "bank" else (
                    {"native."+name for name in policy["rcaeval_native_metrics"]} | {"history_native."+name for name in policy["rcaeval_native_metrics"]} |
                    {"untyped_span_latency_p50_seconds", "untyped_span_latency_p95_seconds"})
                for name in sorted(names):
                    value = window["values"].get(name)
                    reference = name if name.startswith("history_") or name == "trace_error_fraction" else "trace" if name.startswith("trace_") else "untyped_span" if name.startswith("untyped_span_") else name
                    last = quality["last"].get(reference) if value is not None else None
                    if last is not None and last > asof:
                        raise ValueError("Future observation in a feature")
                    if last is not None:
                        used.append(last)
                    writers[0].add({**key, "feature": name, "value": value, "unit": feature_unit(name),
                        "observed": value is not None, "observations": quality["counts"].get(name, 0),
                        "last_used_unix_ns": last, "missing_reason": None if value is not None else "insufficient_or_invalid_observations"})
                writers[1].add({**key, "window_start_unix_ns": window["window_start_unix_ns"],
                    "source": info["source"], "dataset": info["dataset"], "partition": role,
                    "history_ready": window["history_ready"], "eligible_for_bank_scoring": window["eligible_for_bank_scoring"],
                    "eligible_for_bank_fitting": fitting, "maximum_used_unix_ns": max(used) if used else None,
                    "in_training_healthy_interval": healthy_interval, "eligible_for_unsupervised_fitting": fitting or native_fitting,
                    "quality_json": json.dumps(quality, sort_keys=True)})
                if info["source"] == "bank":
                    writers[2].add({**key, **{name: window["values"].get(name) for name in policy["bank_candidate_features"]}})
                    readiness[window["service"]][role+"_eligible"] += window["eligible_for_bank_scoring"]
                    readiness[window["service"]]["training_eligible"] += fitting
                counts["windows"] += 1
                counts["scoring_eligible"] += window["eligible_for_bank_scoring"]
                counts["fitting_eligible"] += fitting or native_fitting
                evaluation.append({**key, "partition": role, "root_service": incident.get("root_service"),
                    "fault_type": incident.get("fault_type"), "inject_start_unix_ns": incident.get("inject_start_unix_ns"),
                    "inject_end_unix_ns": incident.get("inject_end_unix_ns"), "healthy_control": incident.get("healthy_control"),
                    "note": "Injection ground truth, not observed impact or a model input"})
            record["sessions"].append({"session_id": info["session_id"], "partition": role, **counts})
            print(json.dumps(record["sessions"][-1]), flush=True)
        for writer in writers:
            writer.close()
        writers.clear()
        connection.execute("CREATE TABLE parents AS SELECT session,trace,span,MIN(service) service,COUNT(DISTINCT service) services FROM spans GROUP BY session,trace,span")
        connection.execute("CREATE UNIQUE INDEX parent_ids ON parents(session,trace,span)")
        edges = [dict(zip(("dataset", "caller", "callee", "span_links", "first_unix_ns", "last_unix_ns"), row)) for row in connection.execute(
            "SELECT c.dataset,p.service,c.service,COUNT(*),MIN(c.start),MAX(c.end) FROM spans c JOIN parents p ON c.session=p.session AND c.trace=p.trace AND c.parent=p.span WHERE p.services=1 AND p.service<>c.service GROUP BY c.dataset,p.service,c.service")]
        connection.close()
        database.unlink()
        atomic_json(output / "training-topology.json", {"sessions": graph_sessions, "edges": edges,
            "source": "healthy training intervals only; no validation/test or full-source graph"})
        (output / "evaluation-labels.jsonl").write_text("".join(json.dumps(row)+"\n" for row in evaluation), encoding="utf-8")
        atomic_json(output / "readiness.json", {"bank_services": dict(readiness),
            "prototype_count_minimum": policy["minimum_prototype_training_windows_per_service"],
            "prototype_count_check_passed": all(readiness[name]["training_eligible"] >= policy["minimum_prototype_training_windows_per_service"] for name in policy["bank_services"]),
            "sufficient_for_final_research": False, "warning": "Overlapping history and windows are correlated; sessions are independent sampling units"})
        with zipfile.ZipFile(output / "feature-sources.zip", "w", zipfile.ZIP_DEFLATED) as bundle:
            for name, data in source_contents.items():
                bundle.writestr(name, data)
        record["status"] = "completed"
        record["rows"] = {name: pq.ParquetFile(output / (name+".parquet")).metadata.num_rows for name in ("features", "windows", "bank-matrix")}
        record["outputs_sha256"] = {path.name: sha256(path) for path in output.iterdir() if path.is_file() and path.name != "manifest.json"}
        atomic_json(output / "manifest.json", record)
        return record
    except BaseException as error:
        for writer in writers:
            writer.close()
        connection.close()
        record["status"], record["error"] = "failed", str(error)
        atomic_json(output / "manifest.json", record)
        raise


def verify_features(path):
    path = Path(path).resolve()
    manifest = json.loads((path / "manifest.json").read_text())
    if manifest["status"] != "completed":
        raise ValueError("Feature build is incomplete")
    for name, checksum in manifest["outputs_sha256"].items():
        file = (path / name).resolve()
        if not file.is_relative_to(path) or sha256(file) != checksum:
            raise ValueError("Feature artifact checksum mismatch: "+name)
    violations = 0
    for batch in pq.ParquetFile(path / "features.parquet").iter_batches(columns=["asof_unix_ns", "last_used_unix_ns"]):
        for asof, last in zip(batch.column(0).to_pylist(), batch.column(1).to_pylist()):
            violations += last is not None and last > asof
    if violations:
        raise ValueError("Non-causal feature observations")
    graph = json.loads((path / "training-topology.json").read_text())
    allowed = {row["session_id"] for row in manifest["sessions"] if row["partition"] == "train"}
    if not {row["session_id"] for row in graph["sessions"]} <= allowed:
        raise ValueError("Held-out sessions entered the training graph")
    return {"passed": True, "rows": manifest["rows"], "future_observation_violations": violations, "training_graph_sessions": len(graph["sessions"])}


def bank_partition(path, partition, service):
    """Only the explicit numeric allowlist goes to X; keys are returned separately."""
    path = Path(path).resolve()
    if partition not in {"train", "validation", "test"}:
        raise ValueError("Only train/validation/test partitions may be loaded")
    verify_features(path)
    manifest = json.loads((path / "manifest.json").read_text())
    names = manifest["policy"]["bank_candidate_features"]
    if service not in manifest["policy"]["bank_services"]:
        raise ValueError("Unknown Bank service")
    required_flag = "eligible_for_bank_fitting" if partition == "train" else "eligible_for_bank_scoring"
    allowed = set()
    windows = ds.dataset(path / "windows.parquet", format="parquet")
    selected = (ds.field("partition") == partition) & (ds.field("service") == service) & (ds.field(required_flag) == True)
    for batch in windows.scanner(filter=selected, columns=[name for name, _ in KEYS]).to_batches():
        for row in batch.to_pylist():
            allowed.add(tuple(row[name] for name, _ in KEYS))
    vectors, keys = [], []
    matrix = ds.dataset(path / "bank-matrix.parquet", format="parquet")
    for row in rows_for_service(matrix, service):
        if tuple(row[name] for name, _ in KEYS) in allowed:
            if any(row[name] is None or not math.isfinite(row[name]) for name in names):
                raise ValueError("Eligible model row contains an unknown/non-finite value")
            keys.append({name: row[name] for name, _ in KEYS})
            vectors.append({name: row[name] for name in names})
    if len(keys) != len(allowed):
        raise ValueError("Matrix keys do not match partition metadata")
    return pa.Table.from_pylist(vectors, schema=pa.schema([(name, pa.float64()) for name in names])), pa.Table.from_pylist(keys, schema=pa.schema(KEYS))


def rows_for_service(dataset, service):
    for batch in dataset.scanner(filter=ds.field("service") == service, batch_size=8192).to_batches():
        yield from batch.to_pylist()
