"""Check streaming extraction directly from sealed raw OTLP and CPU observations."""

import json
from math import isclose
from pathlib import Path

from experiments.protocol import REPO, atomic_json
from ml_api.inference import FrozenInference
from ml_api.replay import COHORTS, requests_for
from ml_live.normalize import records
from ml_live.stream import WIDTH, WindowStream
from ml_models import two_day_inputs as inputs

CASES = (("dose_confirmation", 1), ("dose_confirmation", 3), ("legacy_nominal", 8), ("healthy_day2", 2))


def equivalent(actual, expected, path="request"):
    if type(actual) is dict and type(expected) is dict:
        if set(actual) != set(expected):
            raise ValueError(f"Key mismatch at {path}: {set(actual) ^ set(expected)}")
        for key in actual:
            equivalent(actual[key], expected[key], path + "." + str(key))
    elif isinstance(actual, (int, float)) and isinstance(expected, (int, float)) and type(actual) is not bool and type(expected) is not bool:
        if not isclose(actual, expected, rel_tol=1e-12, abs_tol=1e-12):
            raise ValueError(f"Numeric mismatch at {path}: {actual} != {expected}")
    elif type(actual) is list and type(expected) is list:
        if len(actual) != len(expected):
            raise ValueError("List length differs at " + path)
        for i, (a, b) in enumerate(zip(actual, expected)):
            equivalent(a, b, path + "." + str(i))
    elif actual != expected:
        raise ValueError(f"Value mismatch at {path}: {actual} != {expected}")


def replay_raw(output):
    output = inputs.confined(output, REPO.parent / "validation")
    if output.exists():
        raise ValueError("Use a new validation directory")
    output.mkdir(parents=True)
    model = FrozenInference()
    results, bindings = [], []
    with (output / "requests.jsonl").open("x", encoding="utf-8") as destination:
        for cohort, ordinal in CASES:
            study = COHORTS[cohort]
            study_path = REPO / "experiments/studies" / study
            session = next(s for s in inputs.read(study_path / "collection.json")["sessions"] if s["ordinal"] == ordinal)
            run = Path(session["run_path"])
            manifest = inputs.read(run / "manifest.json")
            seals = inputs.read(run / "seal.json")
            if seals["manifest_sha256"] != inputs.file_hash(run / "manifest.json"):
                raise ValueError("Raw capture manifest seal differs")
            checksums = inputs.read(run / "checksums.json")
            all_records = []
            for signal in ("metrics", "traces"):
                raw = run / ("raw/" + signal + ".otlp.jsonl")
                if inputs.file_hash(raw) != checksums[raw.relative_to(run).as_posix()]:
                    raise ValueError("Raw OTLP checksum differs")
                for line in raw.read_text(encoding="utf-8").splitlines():
                    all_records.extend((signal, r) for r in records(json.loads(line), signal))
                bindings.append(raw)
            all_records.sort(key=lambda item: WindowStream.event_time(*item))
            cpu_path = run / "raw/cpu-counter-samples.jsonl"
            if inputs.file_hash(cpu_path) != checksums["raw/cpu-counter-samples.jsonl"]:
                raise ValueError("Raw CPU checksum differs")
            samples = [json.loads(line) for line in cpu_path.read_text().splitlines()]
            origin = manifest["measurement_start_unix_ns"]
            capture = origin - manifest["config"]["warmup_seconds"] * 10**9
            generations = {s: row["started_at"] for s, row in manifest["stack_before"].items()}
            stream = WindowStream(origin, capture, generations)
            expected = {body["window_index"]: body for n, body in requests_for(study) if n == ordinal}
            cursor, windows = 0, 0
            for wi, reference in sorted(expected.items()):
                asof = origin + (wi + 1) * WIDTH
                while cursor < len(all_records) and WindowStream.event_time(*all_records[cursor]) <= asof:
                    stream.feed(*all_records[cursor])
                    cursor += 1
                stream.feed_cpu([r for r in samples if origin + wi * WIDTH <= r["observed_unix_ns"] < asof])
                actual = stream.close(wi)
                equivalent(actual, reference)
                inferred, old = model.analyze(actual), model.analyze(reference)
                equivalent(inferred, old, "inference")
                destination.write(json.dumps({"cohort": cohort, "ordinal": ordinal, "payload": actual}, allow_nan=False) + "\n")
                windows += 1
            results.append({"cohort": cohort, "ordinal": ordinal, "windows": windows, "stats": dict(stream.stats),
                            "retained_buckets": len(stream.bins.bins), "pending": len(stream.pending)})
            bindings.extend([run / "manifest.json", run / "checksums.json", cpu_path])
            print(f"Raw streaming parity: {cohort}/{ordinal}, {windows} windows", flush=True)
    atomic_json(output / "summary.json", {"passed": True, "cases": results, "windows": sum(r["windows"] for r in results),
                "scope": "raw event-time parity with complete delivery before close, not real ingestion-latency reconstruction",
                "model_refit": False, "threshold_refit": False})
    for source in [*sorted((REPO / "ml_live").glob("*.py")), REPO / "ml_data/windowing.py", REPO / "ml_api/inference.py"]:
        copied = output / "sources" / source.name
        copied.parent.mkdir(exist_ok=True)
        copied.write_bytes(source.read_bytes())
        bindings.append(copied)
    inputs.finish(output, {"schema": "bank-live-raw-parity/1.0", "status": "completed",
                          "inputs_sha256": {p.relative_to(REPO.parent).as_posix(): inputs.file_hash(p) for p in bindings}})
    inputs.verify_files(output, "bank-live-raw-parity/1.0", "completed")
    return str(output)
