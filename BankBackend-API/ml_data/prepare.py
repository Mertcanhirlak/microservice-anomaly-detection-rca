import hashlib
import json
import sqlite3
from collections import Counter
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from experiments.engine import validate
from experiments.protocol import REPO, RUNS, atomic_json
from ml_data.catalog import partition_catalog
from ml_data.readers import bank_metrics, bank_spans, rca_metrics, rca_spans

VERSION = "telemetry-common/1.1"
BASE = [("session_id", pa.string()), ("source", pa.string()), ("dataset", pa.string())]
METRICS = pa.schema(BASE + [
    ("timestamp_unix_ns", pa.int64()), ("start_unix_ns", pa.int64()), ("service", pa.string()), ("instance", pa.string()),
    ("metric", pa.string()), ("unit", pa.string()), ("semantics", pa.string()), ("temporality_raw", pa.string()),
    ("monotonic", pa.bool_()), ("scope_name", pa.string()), ("scope_version", pa.string()),
    ("attributes_json", pa.string()), ("distribution_json", pa.string()), ("value_int", pa.int64()),
    ("value_float", pa.float64()), ("observed", pa.bool_()), ("missing_reason", pa.string())],
    metadata={b"schema": VERSION.encode(), b"time": b"UTC unix nanoseconds; no filling or resampling"})
SPANS = pa.schema(BASE + [
    ("record_number", pa.int64()), ("trace_id", pa.string()), ("span_id", pa.string()), ("parent_span_id", pa.string()),
    ("service", pa.string()), ("service_raw", pa.string()), ("instance", pa.string()), ("operation", pa.string()),
    ("kind", pa.int32()), ("start_unix_ns", pa.int64()), ("duration_ns", pa.int64()), ("duration_raw", pa.int64()),
    ("duration_unit_raw", pa.string()), ("status_raw", pa.string()), ("status_protocol", pa.string()),
    ("error_observed", pa.bool_()), ("otel_status_raw", pa.string()),
    ("scope_name", pa.string()), ("scope_version", pa.string())], metadata={b"schema": VERSION.encode()})


def sha256(path):
    checksum = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024*1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


class TableWriter:
    def __init__(self, path, schema):
        self.writer = pq.ParquetWriter(path, schema, compression="zstd")
        self.schema, self.buffer, self.count = schema, [], 0

    def add(self, row):
        self.buffer.append(row)
        self.count += 1
        if len(self.buffer) >= 8192:
            self.flush()

    def flush(self):
        if self.buffer:
            self.writer.write_table(pa.Table.from_pylist(self.buffer, schema=self.schema))
            self.buffer.clear()

    def close(self):
        self.flush()
        self.writer.close()


class MetricAudit:
    def __init__(self):
        self.series = {}

    def add(self, row):
        key = tuple(row.get(name) for name in ("session_id", "service", "instance", "metric", "scope_name", "scope_version", "unit", "attributes_json"))
        info = self.series.setdefault(key, {"records": 0, "observed": 0, "explicit_missing": 0,
            "duplicate_timestamps": 0, "out_of_order": 0, "max_observed_gap_ns": None, "first_unix_ns": None,
            "last_unix_ns": None, "previous": None, "seen": set(), "previous_record": None})
        timestamp = row["timestamp_unix_ns"]
        info["records"] += 1
        info["duplicate_timestamps"] += timestamp in info["seen"]
        info["seen"].add(timestamp)
        info["out_of_order"] += info["previous_record"] is not None and timestamp < info["previous_record"]
        info["previous_record"] = timestamp
        if row["observed"]:
            info["observed"] += 1
            if info["previous"] is not None and timestamp >= info["previous"]:
                info["max_observed_gap_ns"] = max(info["max_observed_gap_ns"] or 0, timestamp-info["previous"])
            info["previous"] = timestamp
            info["first_unix_ns"] = timestamp if info["first_unix_ns"] is None else min(info["first_unix_ns"], timestamp)
            info["last_unix_ns"] = timestamp if info["last_unix_ns"] is None else max(info["last_unix_ns"], timestamp)
        else:
            info["explicit_missing"] += 1

    def export(self):
        names = ("session_id", "service", "instance", "metric", "scope_name", "scope_version", "unit", "attributes_json")
        return [{**dict(zip(names, key)), **{name: value for name, value in info.items()
            if name not in {"seen", "previous", "previous_record"}}} for key, info in self.series.items()]


def bank_incident(run, document, fault):
    start, end = document.get("fault_start_unix_ns"), document.get("fault_end_unix_ns")
    source = "bank_control_and_separate_receipt"
    if fault and fault["kind"] == "cpu_quota":
        receipt = json.loads((run / "labels/fault-receipt.json").read_text(encoding="utf-8"))
        if receipt["service"] != fault["target"] or receipt["kind"] != "cpu_quota":
            raise ValueError("CPU receipt does not match the recorded target")
        start, end = receipt["active"]["observed_unix_ns"], receipt["release_started_unix_ns"]
        if not document["measurement_start_unix_ns"] < start < end < document["measurement_end_unix_ns"]:
            raise ValueError("CPU receipt interval is outside the measurement")
        source = "bank_cgroup_cpu_receipt"
    return {"root_service": fault["target"] if fault else None, "fault_type": fault["kind"] if fault else None,
        "inject_start_unix_ns": start, "inject_end_unix_ns": end, "impact_start_unix_ns": None,
        "impact_end_unix_ns": None, "source": source, "healthy_control": not bool(fault)}


def build(output, research, selected_bank=None, include_rcaeval=True):
    output, research = Path(output).resolve(), Path(research).resolve()
    # Never overwrite a prepared dataset or any source directory.
    if output.exists() or any(output.is_relative_to(source) or source.is_relative_to(output)
        for source in (research, RUNS.resolve())):
        raise ValueError("A new, separate output directory is required")
    output.mkdir(parents=True)
    manifest = {"schema": VERSION, "status": "preparing", "sources": [], "sessions": [], "rejected_bank_sessions": [],
        "labels_are_features": False, "model_fitted": False, "source_units_made_comparable": False,
        "adapter_sha256": {path.name: sha256(path) for path in Path(__file__).parent.glob("*.py")},
        "bank_selection": "explicit_run_list" if selected_bank is not None else "all_sealed_runs",
        "rcaeval_samples_included": include_rcaeval,
        "pyarrow_version": pa.__version__}
    atomic_json(output / "manifest.json", manifest)
    writers = [TableWriter(output / "metrics.parquet", METRICS), TableWriter(output / "spans.parquet", SPANS)]
    database = output / "quality-index.sqlite"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE spans(session TEXT, trace TEXT, span TEXT, parent TEXT, service TEXT, start INTEGER, end INTEGER)")
    metric_audit, labels, summaries = MetricAudit(), [], []
    try:
        proof, roles, index_by_case = {"cases": []}, {}, {}
        if include_rcaeval:
            proof_path = research / "evidence/rcaeval_sample_verification.json"
            proof = json.loads(proof_path.read_text(encoding="utf-8"))
            catalog_path = research / "evidence/rcaeval_cases.json"
            index_path = research / "samples/rcaeval/cases.parquet"
            index_evidence_path = research / "evidence/rcaeval_hf_root.json"
            index_evidence = json.loads(index_evidence_path.read_text(encoding="utf-8"))["data"]
            expected_index = next(row for row in index_evidence if row["path"] == "cases.parquet")["lfs"]["oid"]
            if sha256(index_path) != expected_index:
                raise ValueError("Publisher index hash mismatch")
            indexed = pq.read_table(index_path).to_pylist()
            recorded = json.loads(catalog_path.read_text(encoding="utf-8"))
            if sorted(indexed, key=lambda row: row["case"]) != sorted(recorded, key=lambda row: row["case"]):
                raise ValueError("JSON catalog differs from verified publisher index")
            catalog = partition_catalog(indexed)
            index_by_case = {row["case"]: row for row in indexed}
            roles = {row["session_id"]: row for row in catalog}
            atomic_json(output / "split-catalog.json", {"schema": "telemetry-splits/1.0", "catalog_only": True,
                "revision": proof["revision"], "policy": "RE2-OB repetitions 1/2/3: train/validation/test; TT external pending; others development only; overlap components never split",
                "roles": dict(Counter(row["role"] for row in catalog)), "sessions": catalog})
            manifest["sources"] += [{"path": str(proof_path), "sha256": sha256(proof_path)}, {"path": str(catalog_path), "sha256": sha256(catalog_path)}]
            manifest["sources"] += [{"path": str(path), "sha256": sha256(path)} for path in (index_path, index_evidence_path)]
        else:
            atomic_json(output / "split-catalog.json", {"schema": "telemetry-splits/1.0", "catalog_only": True,
                "policy": "Explicit Bank selection; no external dataset or publisher catalog read", "roles": {}, "sessions": []})

        def ingest(info, metrics, spans, incident):
            common = {key: info[key] for key in ("session_id", "source", "dataset")}
            metrics_before, spans_before = writers[0].count, writers[1].count
            services, metric_services = set(), set()
            missing_status, missing_duration = 0, 0
            for row in metrics:
                row = {**common, **row}
                writers[0].add(row)
                metric_audit.add(row)
                metric_services.add(row["service"])
            pending = []
            for number, row in enumerate(spans):
                if not row["service"] or not row["trace_id"] or not row["span_id"]:
                    raise ValueError("Span identity/service missing")
                row = {**common, "record_number": number, **row}
                writers[1].add(row)
                services.add(row["service"])
                missing_status += row["status_raw"] == "null"
                missing_duration += row["duration_ns"] is None
                end = row["start_unix_ns"]+row["duration_ns"] if row["duration_ns"] is not None else None
                pending.append((info["session_id"], row["trace_id"], row["span_id"], row["parent_span_id"], row["service"], row["start_unix_ns"], end))
                if len(pending) >= 8192:
                    connection.executemany("INSERT INTO spans VALUES(?,?,?,?,?,?,?)", pending)
                    pending.clear()
            if pending:
                connection.executemany("INSERT INTO spans VALUES(?,?,?,?,?,?,?)", pending)
            connection.commit()
            labels.append({"session_id": info["session_id"], **incident})
            summaries.append({"session_id": info["session_id"], "metrics": writers[0].count-metrics_before,
                "spans": writers[1].count-spans_before, "span_status_missing": missing_status, "span_duration_missing": missing_duration,
                "metric_services": sorted(metric_services), "trace_services": sorted(services),
                "root_in_trace": incident.get("root_service") in services if incident.get("root_service") else None,
                "services_without_metrics": sorted(services-metric_services), "services_without_spans": sorted(metric_services-services)})
            manifest["sessions"].append(info)
            print(json.dumps({"session": info["session_id"], "metrics": summaries[-1]["metrics"], "spans": summaries[-1]["spans"]}), flush=True)

        for case in proof["cases"] if include_rcaeval else []:
            directory = research / "samples/rcaeval" / case["case"]
            for file in case["files"]:
                if not file.get("sha256"):
                    continue
                path = directory / file["url"].rsplit("/", 1)[1]
                checksum = sha256(path)
                if checksum != file["sha256"]:
                    raise ValueError("Source hash mismatch: "+str(path))
                manifest["sources"].append({"path": str(path), "sha256": checksum})
            label = case["label"]
            if label != index_by_case[case["case"]] or int((directory / "inject_time.txt").read_text()) != label["inject_time"]:
                raise ValueError("Sample labels differ from verified publisher index/time")
            identity = "rcaeval:"+case["case"]
            partition = roles[identity]
            ingest({"session_id": identity, "source": "rcaeval", "dataset": label["dataset"],
                "role": partition["role"], "split_group": partition["split_group"], "source_path": str(directory),
                "start_unix_ns": partition["start_unix_ns"], "end_unix_ns": partition["end_unix_ns"],
                "system": label["system"], "sampling_probability": None, "revision": proof["revision"]},
                rca_metrics(directory, label["system"]), rca_spans(directory, label["system"]),
                {"root_service": label["root_cause_service"], "fault_type": label["fault"],
                    "inject_start_unix_ns": label["inject_time"]*1_000_000_000, "inject_end_unix_ns": None,
                    "impact_start_unix_ns": None, "impact_end_unix_ns": None, "source": "publisher_index",
                    "healthy_before_injection_is_publisher_convention": True})

        for run in sorted(selected_bank if selected_bank is not None else RUNS.iterdir()):
            if not (run / "seal.json").exists():
                continue
            checked = validate(run)
            if not checked["quality_passed"]:
                manifest["rejected_bank_sessions"].append({"path": str(run), "status": checked["status"], "errors": checked["errors"]})
                continue
            document = json.loads((run / "manifest.json").read_text())
            identity = "bank:"+document["run_id"]
            for name in ("manifest.json", "checksums.json", "seal.json"):
                manifest["sources"].append({"path": str(run / name), "sha256": sha256(run / name)})
            fault = document["config"].get("fault")
            if fault and document["config"].get("partition") == "train_candidate":
                raise ValueError("A faulted Bank session cannot enter the healthy training candidate batch")
            # Keep all captured data; these half-open bounds select measurement later.
            ingest({"session_id": identity, "source": "bank", "dataset": "Bank",
                "role": document["config"].get("partition", "development_only"),
                "split_group": document["config"].get("lifecycle_group", identity),
                "source_path": str(run), "start_unix_ns": document["measurement_start_unix_ns"],
                "end_unix_ns": document["measurement_end_unix_ns"], "sampling_probability": 1.0,
                "config": document["config"], "source_fingerprint": document["source"]["fingerprint"]},
                bank_metrics(run), bank_spans(run), bank_incident(run, document, fault))

        for writer in writers:
            writer.close()
        writers.clear()
        print(json.dumps({"phase": "topology_audit"}), flush=True)
        connection.execute("CREATE INDEX span_ids ON spans(session,trace,span)")
        connection.execute("CREATE TABLE parents AS SELECT session,trace,span,MIN(service) AS service,COUNT(DISTINCT service) AS services FROM spans GROUP BY session,trace,span")
        connection.execute("CREATE UNIQUE INDEX parent_ids ON parents(session,trace,span)")
        topology = [dict(zip(("session_id", "caller", "callee", "span_links", "first_unix_ns", "last_unix_ns"), row),
            source="observed_unambiguous_parent_reference", evidence_scope="all_available_recorded_spans", usable_under_masking_without_rebuilding=False)
            for row in connection.execute("SELECT c.session,p.service,c.service,COUNT(*),MIN(c.start),MAX(c.end) FROM spans c JOIN parents p ON c.session=p.session AND c.trace=p.trace AND c.parent=p.span WHERE p.services=1 AND c.service<>p.service GROUP BY c.session,p.service,c.service")]
        parent_audit = [dict(zip(("session_id", "non_root_records", "unresolved_parent_records", "ambiguous_parent_records"), row))
            for row in connection.execute("SELECT c.session,COUNT(*),SUM(p.span IS NULL),SUM(COALESCE(p.services>1,0)) FROM spans c LEFT JOIN parents p ON c.session=p.session AND c.trace=p.trace AND c.parent=p.span WHERE c.parent IS NOT NULL GROUP BY c.session")]
        duplicates = [dict(zip(("session_id", "duplicate_identity_groups", "extra_records"), row)) for row in connection.execute(
            "SELECT session,COUNT(*),SUM(n-1) FROM (SELECT session,trace,span,service,COUNT(*) n FROM spans GROUP BY session,trace,span,service HAVING COUNT(*)>1) GROUP BY session")]
        connection.close()
        database.unlink()
        (output / "incidents.jsonl").write_text("".join(json.dumps(row)+"\n" for row in labels), encoding="utf-8")
        atomic_json(output / "topology.json", topology)
        atomic_json(output / "quality.json", {"schema": VERSION, "sessions": summaries, "series": metric_audit.export(),
            "parent_references": parent_audit, "duplicate_span_identities_retained": duplicates,
            "warning": "Unknown protocol/units remain unknown; duplicate spans retained; incomplete parent references never invent edges; this is not a feature matrix"})
        manifest["status"] = "completed"
        manifest["rows"] = {name: pq.ParquetFile(output / (name+".parquet")).metadata.num_rows for name in ("metrics", "spans")}
        manifest["outputs_sha256"] = {path.name: sha256(path) for path in output.iterdir() if path.is_file() and path.name != "manifest.json"}
        atomic_json(output / "manifest.json", manifest)
        return manifest
    except BaseException as error:
        for writer in writers:
            writer.close()
        connection.close()
        manifest["status"], manifest["error"] = "failed", str(error)
        atomic_json(output / "manifest.json", manifest)
        raise


def verify_prepared(output):
    output = Path(output).resolve()
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("schema") not in {"telemetry-common/1.0", VERSION} or manifest.get("status") != "completed":
        raise ValueError("Prepared dataset is incomplete or incompatible")
    for name, checksum in manifest["outputs_sha256"].items():
        path = (output / name).resolve()
        if not path.is_relative_to(output) or sha256(path) != checksum:
            raise ValueError("Prepared artifact checksum mismatch: "+name)
    quality = json.loads((output / "quality.json").read_text())
    for name, schema in (("metrics", METRICS), ("spans", SPANS)):
        if manifest["schema"] == "telemetry-common/1.0":
            if name == "spans":
                schema = pa.schema([field for field in schema if field.name not in {"scope_name", "scope_version"}], metadata=schema.metadata)
            schema = schema.with_metadata({**schema.metadata, b"schema": manifest["schema"].encode()})
        file = pq.ParquetFile(output / (name+".parquet"))
        if not file.schema_arrow.equals(schema, check_metadata=True) or file.metadata.num_rows != manifest["rows"][name]:
            raise ValueError("Prepared schema/count mismatch: "+name)
        if sum(row[name] for row in quality["sessions"]) != manifest["rows"][name]:
            raise ValueError("Session totals do not match prepared rows")
    return {"passed": True, "sessions": len(manifest["sessions"]), "rows": manifest["rows"], "schema": manifest["schema"]}
