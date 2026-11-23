"""Export label-free API requests and compare real HTTP inference with frozen replays."""

from collections import defaultdict
import json
from math import isclose
from pathlib import Path
from urllib.request import Request, urlopen

import pyarrow.parquet as pq

from experiments.protocol import REPO, atomic_json, digest
from ml_api.inference import FEATURES, REQUEST_SCHEMA
from ml_models import two_day_inputs as inputs, two_day_study as r2

ROOT = REPO.parent
VALIDATION = ROOT / "validation/evidence-fusion-20261106"
COHORTS = {
    "dose_confirmation": "20261106T132742Z-cpu-continuation-2d89e4e5",
    "dose_pilot": "20261106T114731Z-account-dose-check-2d1ea500",
    "weak_interventions": "20261106T104634Z-stable-account-faults-1c8ea55a",
    "healthy_day2": "20261105T140638Z-healthy-quota-continuation-9a2a6a38",
    "legacy_nominal": "20261104T120209Z-cpu-continuation-525d1680",
}


def requests_for(study):
    path = REPO / "experiments/studies" / study
    state = inputs.read(path / "collection.json")
    selected = [s for s in state["sessions"] if s["passed"]]
    data = inputs.COLLECTIONS / study
    evaluation = r2.MODELS / (study + "-evaluation")
    evaluated = inputs.verify_files(evaluation, "bank-cpu-study-evaluation/1.0", "completed")
    if evaluated["collection_sha256"] != inputs.file_hash(path / "collection.json"):
        raise ValueError("API replay collection binding differs")
    manifests = {s["ordinal"]: inputs.read(Path(s["run_path"]) / "manifest.json") for s in selected}
    ids = {"bank:" + m["run_id"] for m in manifests.values()}
    services = inputs.read(data / "features/manifest.json")["policy"]["bank_services"]
    numeric = {inputs.identity(row): (window, row)
               for service in services for window, row in r2.numeric_rows(data / "features", service, ids)}
    p95 = {inputs.identity(r): r for r in pq.read_table(data / "features/features.parquet",
            filters=[("feature", "=", "trace_latency_p95_seconds")]).to_pylist()}
    counters = {s["ordinal"]: {(r["service"], r["window_index"]): r for r in s["windows"]}
                for s in inputs.read(path / "counter-review.json")["sessions"]}
    for session in selected:
        ordinal = session["ordinal"]
        manifest = manifests[ordinal]
        sid = "bank:" + manifest["run_id"]
        origin = manifest["measurement_start_unix_ns"]
        for wi in range(manifest["config"]["duration_seconds"] // 10):
            asof = origin + (wi + 1) * 10**10
            request = {"schema": REQUEST_SCHEMA, "reference_start_unix_ns": str(origin),
                       "capture_start_unix_ns": str(origin - manifest["config"]["warmup_seconds"] * 10**9),
                       "window_index": wi, "services": []}
            for service in sorted(services):
                key = sid, service, wi, asof
                window, values = numeric[key]
                q = window["quality"]
                q = {**q, "last": {k: str(v) if v is not None else None for k, v in q["last"].items()}}
                trace = p95[key]
                current = counters[ordinal][service, wi]
                previous = counters[ordinal].get((service, wi - 1)) if wi not in (0, 6) else None
                generation = manifest["stack_before"][service]["started_at"]
                request["services"].append({"service": service, "features": {n: values[n] for n in FEATURES}, "quality": q,
                    "trace_p95_seconds": trace["value"] if trace["observed"] else None,
                    "trace_p95_last_unix_ns": str(trace["last_used_unix_ns"]) if trace["observed"] and trace["last_used_unix_ns"] is not None else None,
                    "cpu": {"rate": current["throttled_seconds_per_second"],
                        "previous_rate": previous["throttled_seconds_per_second"] if previous else None,
                        "previous_asof_unix_ns": str(previous["asof_unix_ns"]) if previous else None,
                        "generation": generation, "previous_generation": generation if previous else None}})
            yield ordinal, request


def export_example():
    request = next(body for ordinal, body in requests_for(COHORTS["dose_confirmation"])
                   if ordinal == 3 and body["window_index"] == 7)
    path = REPO / "assets/ml-api-example.json"
    atomic_json(path, request)
    return path


def http_json(url, body=None):
    data = json.dumps(body, allow_nan=False).encode() if body is not None else None
    request = Request(url, data=data, headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=20) as response:
        return json.loads(response.read())


def replay_http(url, output):
    output = inputs.confined(output, ROOT / "validation")
    if output.exists():
        raise ValueError("Use a new replay output directory")
    references = {}
    bindings = []
    for path, schema in ((VALIDATION / "replay-v1", "bank-evidence-replay/1.0"),
                         (VALIDATION / "legacy-nominal-v1", "bank-evidence-review/1.0")):
        record = inputs.verify_files(path, schema, "completed")
        inputs.verify_bindings(record["inputs_sha256"])
        bindings.append(path / "manifest.json")
        for line in (path / "windows.jsonl").read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            cohort = row.get("cohort", "legacy_nominal")
            references[cohort, row["ordinal"], row["window_index"]] = row
    health = http_json(url + "/health")
    if health.get("service") != "bank-ml-analysis" or not health.get("ready"):
        raise ValueError("Unexpected API service")
    output.mkdir(parents=True)
    source_bindings = []
    for name in ("inference.py", "server.py", "contract.json", "replay.py"):
        copied = output / "sources" / name
        copied.parent.mkdir(exist_ok=True)
        copied.write_bytes((REPO / "ml_api" / name).read_bytes())
        source_bindings.append(copied)
    expected_implementation = digest({n: inputs.file_hash(output / "sources" / n) for n in ("inference.py", "server.py")})
    if health["identities"]["implementation"] != expected_implementation:
        raise ValueError("Restart the API after implementation changes")
    summaries = defaultdict(lambda: {"windows": 0, "service_predictions": 0})
    with (output / "responses.jsonl").open("x", encoding="utf-8") as stream:
        for cohort, study in COHORTS.items():
            evaluation = r2.MODELS / (study + "-evaluation")
            predictions = {inputs.identity(r): r for r in
                           [json.loads(line) for line in (evaluation / "predictions.jsonl").read_text().splitlines()]}
            state = inputs.read(REPO / "experiments/studies" / study / "collection.json")
            ids = {s["ordinal"]: "bank:" + inputs.read(Path(s["run_path"]) / "manifest.json")["run_id"] for s in state["sessions"] if s["passed"]}
            bindings.append(evaluation / "manifest.json")
            for ordinal, payload in requests_for(study):
                response = http_json(url + "/analyze-window", payload)
                key = cohort, ordinal, payload["window_index"]
                expected = references[key]
                evidence = response["evidence"]
                for name in ("signals", "cpu_source_candidate", "application_source_candidate", "ml_source_candidate", "source_status", "missing_cpu_decisions"):
                    if evidence[name] != expected[name]:
                        raise ValueError(f"API evidence mismatch at {key}: {name}")
                if response["identities"] != health["identities"]:
                    raise ValueError("API implementation or model identity changed during replay")
                asof = int(response["asof_unix_ns"])
                for detail in response["services"]:
                    ref = predictions[ids[ordinal], detail["service"], payload["window_index"], asof]
                    head = ref["heads"]["directional_robust"]
                    actual = detail["ml"]["heads"]["directional_robust"]
                    if detail["ml"]["alarm"] != ref["alarm"] or actual["threshold"] != head["threshold"]:
                        raise ValueError(f"ML decision mismatch at {key}")
                    if (actual["score"] is None) != (head["score"] is None) or (actual["score"] is not None and
                            not isclose(actual["score"], head["score"], abs_tol=1e-12, rel_tol=1e-12)):
                        raise ValueError(f"ML score mismatch at {key}")
                summaries[cohort]["windows"] += 1
                summaries[cohort]["service_predictions"] += len(response["services"])
                stream.write(json.dumps({"cohort": cohort, "ordinal": ordinal, "response": response}, allow_nan=False) + "\n")
            print(f"API matched {cohort}: {summaries[cohort]}", flush=True)
    if sum(r["windows"] for r in summaries.values()) != len(references):
        raise ValueError("API replay inventory differs")
    atomic_json(output / "summary.json", {"passed": True, "cohorts": dict(summaries), "identities": health["identities"],
                "model_refit": False, "threshold_refit": False, "live_ingestion": False})
    bindings.extend(source_bindings)
    inputs.finish(output, {"schema": "bank-ml-api-replay/1.0", "status": "completed", "scope": "engineering parity on development records",
        "inputs_sha256": {p.relative_to(ROOT).as_posix(): inputs.file_hash(p) for p in bindings}})
    inputs.verify_files(output, "bank-ml-api-replay/1.0", "completed")
    return str(output)
