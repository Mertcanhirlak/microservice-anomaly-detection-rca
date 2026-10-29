"""Read-only public dataset discovery and bounded sample downloads.

Run with the bundled Python. Files are cached under research/evidence and
research/samples. No code supplied by a dataset is executed.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import math
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "research" / "evidence"
SAMPLES = ROOT / "research" / "samples"
AGENT = "microservice-graduation-data-research/1.0"


def get(url: str, limit: int = 8_000_000) -> tuple[bytes, dict]:
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=60) as response:
        size = response.headers.get("Content-Length")
        if size and int(size) > limit:
            raise ValueError(f"Response exceeds {limit} byte limit")
        payload = response.read(limit + 1)
        if len(payload) > limit:
            raise ValueError(f"Response exceeds {limit} byte limit")
        return payload, {
            "url": url,
            "http_status": response.status,
            "bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "verified_at_utc": datetime.now(timezone.utc).isoformat(),
        }


def get_json(url: str):
    payload, proof = get(url)
    return json.loads(payload), proof


def save_json(path: Path, value):
    def clean(item):
        if isinstance(item, float) and not math.isfinite(item):
            return None
        if isinstance(item, dict):
            return {k: clean(v) for k, v in item.items()}
        if isinstance(item, (list, tuple)):
            return [clean(v) for v in item]
        return item

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(clean(value), ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def catalog():
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    urls = {
        "rcaeval_hf": "https://huggingface.co/api/datasets/phamquiluan/RCAEval",
        "rcaeval_hf_root": "https://huggingface.co/api/datasets/phamquiluan/RCAEval/tree/main?recursive=false&expand=false",
        "rcaeval_zenodo": "https://zenodo.org/api/records/14590730",
        "eadro_zenodo": "https://zenodo.org/api/records/7615394",
        "lo2v2_zenodo": "https://zenodo.org/api/records/16982696",
        "lo2v2_current_zenodo": "https://zenodo.org/api/records/18937117",
        "propagation_benchmark_zenodo": "https://zenodo.org/api/records/17105974",
        "propagation_artifact_zenodo": "https://zenodo.org/api/records/19522409",
    }

    def one(item):
        name, url = item
        try:
            data, proof = get_json(url)
            save_json(EVIDENCE / f"{name}.json", {"access": proof, "data": data})
            if "zenodo" in name:
                return {
                    "source": name,
                    "http_status": proof["http_status"],
                    "license": data.get("metadata", {}).get("license"),
                    "files": [{"name": x["key"], "bytes": x["size"]} for x in data.get("files", [])],
                }
            if name == "rcaeval_hf_root":
                return {"source": name, "directories": sum(x["type"] == "directory" for x in data), "root_files": [x["path"] for x in data if x["type"] == "file"]}
            return {"source": name, "revision": data.get("sha"), "private": data.get("private"), "gated": data.get("gated")}
        except Exception as exc:
            failure = {"source": name, "error": str(exc)}
            save_json(EVIDENCE / f"{name}_error.json", failure)
            return failure

    for result in ThreadPoolExecutor(max_workers=4).map(one, urls.items()):
        print(json.dumps(result, ensure_ascii=False))


def repositories():
    repos = {
        "gaia": "CloudWise-OpenSource/GAIA-DataSet",
        "nezha": "IntelligentDDS/Nezha",
        "openrca": "microsoft/OpenRCA",
        "ad_microservice": "Mohamed164/AD-microservice-app",
        "eadro": "BEbillionaireUSD/Eadro",
    }

    def one(item):
        name, repo = item
        try:
            info, proof = get_json(f"https://api.github.com/repos/{repo}")
            tree, tree_proof = get_json(f"https://api.github.com/repos/{repo}/git/trees/{info['default_branch']}?recursive=1")
            readme, readme_proof = get_json(f"https://api.github.com/repos/{repo}/readme")
            text = base64.b64decode(readme["content"]).decode("utf-8-sig")
            (EVIDENCE / f"{name}_README.md").write_text(text, encoding="utf-8")
            save_json(EVIDENCE / f"{name}_repository.json", {"access": proof, "tree_access": tree_proof, "readme_access": readme_proof, "repository": info, "tree": tree})
            interesting = [x for x in tree.get("tree", []) if x["type"] == "blob" and x["path"].lower().endswith((".csv", ".json", ".parquet", ".zip", ".pkl", ".npy", ".npz", ".gz", ".tar", "license"))]
            return {"source": name, "revision": tree.get("sha"), "license": info.get("license"), "truncated": tree.get("truncated"), "data_files": len(interesting), "examples": [{"path": x["path"], "bytes": x.get("size")} for x in interesting[:12]]}
        except Exception as exc:
            failure = {"source": name, "error": str(exc)}
            save_json(EVIDENCE / f"{name}_error.json", failure)
            return failure

    for result in ThreadPoolExecutor(max_workers=4).map(one, repos.items()):
        print(json.dumps(result, ensure_ascii=False))


def rcaeval_index():
    # A research-only wheel can be installed here without changing the project.
    sys.path.insert(0, str(ROOT / "tmp" / "research_runtime"))
    import pyarrow.parquet as pq

    info = json.loads((EVIDENCE / "rcaeval_hf.json").read_text(encoding="utf-8"))["data"]
    revision = info["sha"]
    base = f"https://huggingface.co/datasets/phamquiluan/RCAEval/resolve/{revision}/"
    output = SAMPLES / "rcaeval" / "cases.parquet"
    output.parent.mkdir(parents=True, exist_ok=True)
    payload, proof = get(base + "cases.parquet")
    output.write_bytes(payload)
    table = pq.read_table(output)
    rows = table.to_pylist()
    save_json(EVIDENCE / "rcaeval_index_access.json", proof)
    save_json(EVIDENCE / "rcaeval_cases.json", rows)
    summary = {
        "revision": revision,
        "rows": len(rows),
        "schema": str(table.schema),
        "first_rows": rows[:2],
        "datasets": dict(Counter(str(x.get("dataset")) for x in rows)),
    }
    save_json(EVIDENCE / "rcaeval_index_summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, default=str))
    readme, _ = get(base + "README.md")
    (EVIDENCE / "rcaeval_hf_README.md").write_bytes(readme)


def rcaeval_samples():
    sys.path.insert(0, str(ROOT / "tmp" / "research_runtime"))
    import pyarrow.parquet as pq
    import numpy as np

    info = json.loads((EVIDENCE / "rcaeval_hf.json").read_text(encoding="utf-8"))["data"]
    revision = info["sha"]
    rows = json.loads((EVIDENCE / "rcaeval_cases.json").read_text(encoding="utf-8"))
    selections = [
        ("RE1-OB", "cpu", None),
        ("RE2-OB", "cpu", None),
        ("RE2-OB", "delay", "checkoutservice"),
        ("RE2-TT", "socket", "ts-order-service"),
        ("RE2-SS", "cpu", None),
        ("RE3-OB", "f1", None),
    ]
    results = []
    total_bytes = 0
    for dataset, fault, preferred in selections:
        candidates = [x for x in rows if x["dataset"] == dataset and x["fault"] == fault]
        preferred_cases = [x for x in candidates if x["root_cause_service"] == preferred]
        row = (preferred_cases or candidates)[0]
        case = row["case"]
        tree, tree_proof = get_json(f"https://huggingface.co/api/datasets/phamquiluan/RCAEval/tree/{revision}/{case}")
        save_json(EVIDENCE / f"{case}_files.json", {"access": tree_proof, "files": tree})
        result = {"case": case, "label": row, "files": []}
        for file in tree:
            path = file["path"]
            if file["type"] != "file" or not path.endswith(("metrics.parquet", "traces.parquet", "inject_time.txt", "root_cause.txt")):
                continue
            if file["size"] > 40_000_000 or total_bytes + file["size"] > 100_000_000:
                result["files"].append({"path": path, "status": "skipped_sample_budget", "bytes": file["size"]})
                continue
            url = f"https://huggingface.co/datasets/phamquiluan/RCAEval/resolve/{revision}/{path}"
            output = SAMPLES / "rcaeval" / path
            output.parent.mkdir(parents=True, exist_ok=True)
            if output.exists() and output.stat().st_size == file["size"]:
                payload = output.read_bytes()
                proof = {"url": url, "http_status": "cached", "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}
            else:
                payload, proof = get(url, limit=40_000_000)
                output.write_bytes(payload)
            total_bytes += len(payload)
            expected_sha = file.get("lfs", {}).get("oid")
            proof["expected_lfs_sha256"] = expected_sha
            proof["sha256_matches_lfs"] = proof["sha256"] == expected_sha if expected_sha else None
            if expected_sha and proof["sha256"] != expected_sha:
                raise ValueError(f"Checksum mismatch: {path}")
            if path.endswith(".txt"):
                proof["text"] = payload.decode("utf-8-sig").strip()
            else:
                pf = pq.ParquetFile(output)
                proof.update({"rows": pf.metadata.num_rows, "columns": pf.schema_arrow.names, "schema": str(pf.schema_arrow)})
                if path.endswith("metrics.parquet"):
                    df = pf.read().to_pandas()
                    times = df["time"]
                    metric = df.drop(columns="time")
                    valid_steps = []
                    for col in metric.columns:
                        t = times[metric[col].notna()].to_numpy()
                        if len(t) > 1:
                            valid_steps.append(float(np.median(np.diff(t))))
                    proof["quality"] = {
                        "time_min": int(times.min()), "time_max": int(times.max()),
                        "sorted": bool(times.is_monotonic_increasing),
                        "duplicate_timestamps": int(times.duplicated().sum()),
                        "normal_rows": int((times < row["inject_time"]).sum()),
                        "faulty_rows": int((times >= row["inject_time"]).sum()),
                        "missing_fraction": float(metric.isna().to_numpy().mean()),
                        "all_null_columns": metric.columns[metric.isna().all()].tolist(),
                        "constant_observed_columns": metric.columns[metric.nunique(dropna=True) <= 1].tolist(),
                        "observed_median_interval_seconds_range": [min(valid_steps), max(valid_steps)] if valid_steps else [],
                    }
                    proof["example"] = df.head(1).iloc[:, :6].to_dict(orient="records")
                else:
                    wanted = [c for c in ["time", "serviceName", "duration", "statusCode", "parentSpanID"] if c in pf.schema_arrow.names]
                    services, statuses = Counter(), Counter()
                    min_time = max_time = None
                    empty_parents = 0
                    min_duration = max_duration = None
                    for batch in pf.iter_batches(batch_size=32768, columns=wanted):
                        d = batch.to_pydict()
                        services.update(str(x) for x in d.get("serviceName", []))
                        statuses.update(str(x) for x in d.get("statusCode", []))
                        ts = [x for x in d.get("time", []) if x is not None]
                        ds = [x for x in d.get("duration", []) if x is not None]
                        if ts:
                            min_time = min(ts) if min_time is None else min(min_time, min(ts))
                            max_time = max(ts) if max_time is None else max(max_time, max(ts))
                        if ds:
                            min_duration = min(ds) if min_duration is None else min(min_duration, min(ds))
                            max_duration = max(ds) if max_duration is None else max(max_duration, max(ds))
                        empty_parents += sum(x in (None, "", "0", "0000000000000000") for x in d.get("parentSpanID", []))
                    proof["trace_summary"] = {"services": dict(services), "statuses": dict(statuses), "time_range_raw": [min_time, max_time], "duration_range_raw": [min_duration, max_duration], "empty_or_root_parent_count": empty_parents}
            result["files"].append(proof)
        results.append(result)
        save_json(EVIDENCE / "rcaeval_sample_verification.json", {"revision": revision, "downloaded_bytes": total_bytes, "cases": results})
        print(json.dumps({"case": case, "files": [{"name": x.get("url", x.get("path", "")).split("/")[-1], "bytes": x.get("bytes"), "rows": x.get("rows"), "status": x.get("status", x.get("http_status")), "checksum": x.get("sha256_matches_lfs"), "quality": x.get("quality")} for x in result["files"]]}, ensure_ascii=False), flush=True)
    print(json.dumps({"downloaded_bytes": total_bytes, "cases": len(results)}))


def alternatives():
    """Fetch small originals; do not unpickle or execute supplied artifacts."""
    records = []

    def fetch_sample(name, url, limit=8_000_000, expected_md5=None):
        payload, proof = get(url, limit=limit)
        target = SAMPLES / "alternatives" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        if expected_md5:
            proof["md5_matches_publisher"] = hashlib.md5(payload).hexdigest() == expected_md5
            if not proof["md5_matches_publisher"]:
                raise ValueError(f"Checksum mismatch: {name}")
        if name.endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                files = archive.infolist()
                proof["archive_files"] = len(files)
                proof["archive_uncompressed_bytes"] = sum(x.file_size for x in files)
                proof["archive_entries"] = [{"name": x.filename, "bytes": x.file_size} for x in files]
                examples = []
                for item in files:
                    if item.filename.startswith("__MACOSX/"):
                        continue
                    if item.filename.lower().endswith((".csv", ".json", ".txt")) and 0 < item.file_size < 500_000:
                        with archive.open(item) as stream:
                            examples.append({"path": item.filename, "head": stream.read(2000).decode("utf-8-sig", errors="replace")})
                        if len(examples) >= 3:
                            break
                proof["text_examples"] = examples
        elif name.endswith(".json"):
            value = json.loads(payload)
            proof["json_type"] = type(value).__name__
            proof["example"] = value[:2] if isinstance(value, list) else dict(list(value.items())[:2])
        elif name.endswith(".csv"):
            proof["head"] = "\n".join(payload.decode("utf-8-sig").splitlines()[:3])
        records.append({"sample": name, **proof})
        save_json(EVIDENCE / "alternative_sample_verification.json", records)
        print(json.dumps({"sample": name, "http_status": proof["http_status"], "bytes": proof["bytes"], "archive_files": proof.get("archive_files"), "md5_matches_publisher": proof.get("md5_matches_publisher"), "head": str(proof.get("head", proof.get("example", "")))[:800]}, ensure_ascii=False), flush=True)

    # Snapshot-pinned, small raw Nezha metric, trace, dependency and fault files.
    repo = json.loads((EVIDENCE / "nezha_repository.json").read_text(encoding="utf-8"))
    revision = repo["tree"]["sha"]
    base = f"https://raw.githubusercontent.com/IntelligentDDS/Nezha/{revision}/"
    files = {
        "nezha_fault_list.json": "rca_data/2022-08-22/2022-08-22-fault_list.json",
        "nezha_metrics.csv": "construct_data/2022-08-22/metric/checkoutservice-578fcf4766-9csqn_metric.csv",
        "nezha_traces.csv": "construct_data/2022-08-22/trace/03_51_trace.csv",
        "nezha_dependencies.csv": "construct_data/2022-08-22/metric/dependency.csv",
    }
    for name, path in files.items():
        fetch_sample(name, base + path)

    repo = json.loads((EVIDENCE / "gaia_repository.json").read_text(encoding="utf-8"))
    revision = repo["tree"]["sha"]
    fetch_sample("gaia_run.zip", f"https://raw.githubusercontent.com/CloudWise-OpenSource/GAIA-DataSet/{revision}/MicroSS/run/run.zip")

    repo = json.loads((EVIDENCE / "ad_microservice_repository.json").read_text(encoding="utf-8"))
    revision = repo["tree"]["sha"]
    base = f"https://raw.githubusercontent.com/Mohamed164/AD-microservice-app/{revision}/"
    fetch_sample("ad_microservice_actions.csv", base + "13-05-2024/13-05-2024_FIS_Experiment_Actions.csv")
    # The 47 MB metrics file is only prefix-probed, never called a full download.
    url = base + "13-05-2024/13-05-2024_metrics.csv"
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Range": "bytes=0-131071"})
    with urllib.request.urlopen(req, timeout=60) as response:
        payload = response.read(131072)
        proof = {"sample": "ad_microservice_metrics_prefix.csv", "url": url, "http_status": response.status, "bytes": len(payload), "partial_only": True, "content_range": response.headers.get("Content-Range"), "verified_at_utc": datetime.now(timezone.utc).isoformat(), "sha256": hashlib.sha256(payload).hexdigest()}
    (SAMPLES / "alternatives" / proof["sample"]).write_bytes(payload)
    proof["head"] = payload.decode("utf-8-sig").splitlines()[0]
    records.append(proof)
    save_json(EVIDENCE / "alternative_sample_verification.json", records)
    print(json.dumps({"sample": proof["sample"], "http_status": proof["http_status"], "bytes": len(payload), "partial_only": True}))

    data = json.loads((EVIDENCE / "eadro_zenodo.json").read_text(encoding="utf-8"))["data"]
    file = next(x for x in data["files"] if x["key"] == "TT Dataset.zip")
    fetch_sample("eadro_TT_Dataset.zip", file["links"]["self"], limit=55_000_000, expected_md5=file["checksum"].removeprefix("md5:"))


def archive_probes():
    results = []
    for source, wanted in [
        ("rcaeval_zenodo", "RE2-OB.zip"),
        ("lo2v2_current_zenodo", "LO2v2-metrics.zip"),
        ("propagation_benchmark_zenodo", "rcabench-absolute_anomaly.tar.gz"),
    ]:
        data = json.loads((EVIDENCE / f"{source}.json").read_text(encoding="utf-8"))["data"]
        file = next(x for x in data["files"] if x["key"] == wanted)
        url = file["links"]["self"]
        try:
            req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Range": "bytes=0-1023"})
            with urllib.request.urlopen(req, timeout=60) as response:
                payload = response.read(1024)
                result = {
                    "source": source, "file": wanted, "url": url,
                    "http_status": response.status, "bytes_read": len(payload),
                    "content_range": response.headers.get("Content-Range"),
                    "magic_hex": payload[:8].hex(),
                    "advertised_bytes": file["size"], "partial_only": True,
                    "verified_at_utc": datetime.now(timezone.utc).isoformat(),
                }
        except Exception as exc:
            result = {"source": source, "file": wanted, "error": str(exc)}
        results.append(result)
        save_json(EVIDENCE / "archive_access_probes.json", results)
        print(json.dumps(result), flush=True)


def audit():
    """Recompute findings from downloaded data, without network access."""
    sys.path.insert(0, str(ROOT / "tmp" / "research_runtime"))
    import pyarrow.parquet as pq

    rows = json.loads((EVIDENCE / "rcaeval_cases.json").read_text(encoding="utf-8"))
    datasets = []
    for dataset in sorted({r["dataset"] for r in rows}):
        group = [r for r in rows if r["dataset"] == dataset]
        overlaps = [
            {"cases": [a["case"], b["case"]], "overlap_seconds_inclusive": min(a["time_end"], b["time_end"]) - max(a["time_start"], b["time_start"]) + 1}
            for i, a in enumerate(group) for b in group[i + 1:]
            if a["time_start"] <= b["time_end"] and b["time_start"] <= a["time_end"]
        ]
        datasets.append({
            "dataset": dataset, "cases": len(group),
            "logs_available": sum(r["has_logs"] for r in group),
            "traces_available": sum(r["has_traces"] for r in group),
            "faults": dict(Counter(r["fault"] for r in group)),
            "zero_normal_cases": [r["case"] for r in group if r["normal_timesteps"] == 0],
            "overlapping_metric_time_ranges": overlaps,
            "normal_rows_minmax": [min(r["normal_timesteps"] for r in group), max(r["normal_timesteps"] for r in group)],
            "repetition_values": sorted({r["repetition"] for r in group}),
        })
    sample = json.loads((EVIDENCE / "rcaeval_sample_verification.json").read_text(encoding="utf-8"))
    verified_files = 0
    for case in sample["cases"]:
        for receipt in case["files"]:
            if "sha256" not in receipt:
                continue
            path = SAMPLES / "rcaeval" / case["case"] / receipt["url"].split("/")[-1]
            if hashlib.sha256(path.read_bytes()).hexdigest() != receipt["sha256"]:
                raise ValueError(f"Local sample changed: {path}")
            verified_files += 1
    root = json.loads((EVIDENCE / "rcaeval_hf_root.json").read_text(encoding="utf-8"))["data"]
    expected_index_sha = next(x for x in root if x["path"] == "cases.parquet")["lfs"]["oid"]
    index_matches = hashlib.sha256((SAMPLES / "rcaeval" / "cases.parquet").read_bytes()).hexdigest() == expected_index_sha
    if not index_matches:
        raise ValueError("Index checksum mismatch")
    sample_findings = []
    trace_rows = 0
    for case in sample["cases"]:
        finding = {"case": case["case"], "root_cause_service": case["label"]["root_cause_service"]}
        metrics = next(x for x in case["files"] if x["url"].endswith("metrics.parquet"))
        finding["metric_rows"] = metrics["rows"]
        finding["metric_columns"] = len(metrics["columns"]) - 1
        finding["missing_fraction"] = metrics["quality"]["missing_fraction"]
        traces = next((x for x in case["files"] if x["url"].endswith("traces.parquet")), None)
        if traces:
            trace_rows += traces["rows"]
            path = SAMPLES / "rcaeval" / case["case"] / "traces.parquet"
            pf = pq.ParquetFile(path)
            ts_min = ts_max = None
            millis_match = millis_total = 0
            for batch in pf.iter_batches(batch_size=65536, columns=["startTimeMillis", "startTime"]):
                d = batch.to_pydict()
                starts = [v for v in d["startTime"] if v is not None]
                if starts:
                    ts_min = min(starts) if ts_min is None else min(ts_min, min(starts))
                    ts_max = max(starts) if ts_max is None else max(ts_max, max(starts))
                for millis, micros in zip(d["startTimeMillis"], d["startTime"]):
                    if millis is not None and micros is not None:
                        millis_total += 1
                        millis_match += int(millis == micros // 1000)
            names = traces["trace_summary"]["services"]
            metric_service_names = {c.rsplit("_", 1)[0] for c in metrics["columns"] if c != "time"}
            finding.update({
                "trace_rows": traces["rows"],
                "trace_status_missing_rows": traces["trace_summary"]["statuses"].get("None", 0),
                "root_service_name_observed_in_trace": finding["root_cause_service"] in names,
                "trace_service_names_without_exact_metric_name": sorted(set(names) - metric_service_names),
                "trace_start_microseconds_range": [ts_min, ts_max],
                "startTimeMillis_matches_floor_startTime_div_1000": [millis_match, millis_total],
            })
        sample_findings.append(finding)
    result = {"revision": sample["revision"], "index_cases": len(rows), "index_sha256_matches_lfs": index_matches, "local_sample_files_sha256_verified": verified_files, "datasets": datasets, "downloaded_case_count": len(sample["cases"]), "downloaded_telemetry_bytes": sample["downloaded_bytes"], "downloaded_trace_rows": trace_rows, "sample_findings": sample_findings}
    save_json(EVIDENCE / "data_quality_audit.json", result)
    print(json.dumps({k: result[k] for k in ["index_cases", "downloaded_case_count", "downloaded_telemetry_bytes", "downloaded_trace_rows", "sample_findings"]}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["catalog", "repositories", "index", "samples", "alternatives", "probes", "audit"])
    args = parser.parse_args()
    {"catalog": catalog, "repositories": repositories, "index": rcaeval_index, "samples": rcaeval_samples, "alternatives": alternatives, "probes": archive_probes, "audit": audit}[args.stage]()
