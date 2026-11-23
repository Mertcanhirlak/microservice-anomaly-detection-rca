"""Compare the frozen alarm decisions with the same windows scored using only 5xx."""

import argparse
from collections import Counter, defaultdict
from copy import deepcopy
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.protocol import atomic_json
from ml_api.inference import FrozenInference
from ml_live import validation as live
from ml_live.replay import equivalent
from ml_live.stream import WindowStream
from scripts.evaluate_trace_sources import bound_run


def replay(run):
    metadata = live.read(run / "live/manifest.json")["session_binding"]
    stream = WindowStream(int(metadata["reference_start_unix_ns"]), int(metadata["capture_start_unix_ns"]),
                          metadata["generations"])
    for entry in live.lines(run / "live/input-journal.jsonl"):
        if entry["kind"] == "document":
            stream.feed_document(entry["signal"], entry["document"])
        elif entry["kind"] == "cpu":
            stream.feed_cpu(entry["samples"])
        elif entry["kind"] == "close":
            yield stream.close(entry["window_index"]), stream.http_status_counts


def model_head(service):
    return next(iter(service["ml"]["heads"].values()))


def compare(before, after):
    difference = {}
    for left, right in zip(before["services"], after["services"], strict=True):
        a, b = model_head(left), model_head(right)
        equivalent(left["service"], right["service"])
        equivalent(a["threshold"], b["threshold"])
        difference[left["service"]] = {
            "error_fraction": [left["application"]["error_fraction"], right["application"]["error_fraction"]],
            "error_alarm": [left["application"]["error_alarm"], right["application"]["error_alarm"]],
            "application_alarm": [left["application"]["alarm"], right["application"]["alarm"]],
            "model_alarm": [a["alarm"], b["alarm"]],
            "model_score": [a["score"], b["score"]],
            "model_threshold": a["threshold"],
        }
    return {"application": [r["evidence"]["signals"]["application"] for r in (before, after)],
            "r2": [r["evidence"]["signals"]["r2"] for r in (before, after)], "services": difference}


def evaluate(studies):
    inference = FrozenInference()
    totals = defaultdict(Counter)
    sessions = []
    sensitivity = None
    for study in studies:
        study = live.confined(study)
        state, prior = (study / name for name in ("state.json", "application-fault-evaluation.json"))
        state_sha = live.hashed(state)
        live.require(live.read(prior)["state_sha256"] == state_sha
                     and live.read(prior.with_name(prior.stem + "-seal.json"))["evaluation_sha256"] == live.hashed(prior),
                     "Study state or evaluation changed")
        collection = live.read(state)
        live.require(collection["status"] == "completed", "A completed study is required")
        for record, saved in zip(collection["sessions"], live.read(prior)["sessions"], strict=True):
            equivalent(record["ordinal"], saved["ordinal"])
            run, _ = bound_run({"run": record["run_path"], "seal_sha256": record["capture_seal_sha256"]})
            requests = run / "live/requests.jsonl"
            equivalent(live.hashed(requests), live.read(run / "checksums.json")["live/requests.jsonl"])
            windows, implementations = [], set()
            for (payload, counts), sent, received, archived in zip(
                    replay(run), live.lines(requests), live.lines(run / "live/responses.jsonl"), saved["windows"], strict=True):
                equivalent(payload, sent["payload"])
                equivalent(payload["window_index"], archived["index"])
                before = inference.analyze(payload)
                recorded = received["response"]
                # The API and panel transport may have changed across captures.
                implementations.add(recorded["identities"]["implementation"])
                equivalent(before, {**recorded, "identities": {**recorded["identities"],
                           "implementation": before["identities"]["implementation"]}})
                equivalent({k: before["evidence"]["signals"][k] for k in archived["signals"]}, archived["signals"])
                only_5xx = deepcopy(payload)
                phase, stats = archived["phase"], totals[archived["phase"]]
                stats["windows"] += 1
                for row in only_5xx["services"]:
                    counts_for_service = counts[row["service"]]
                    if counts_for_service is None:
                        stats["invalid_service_windows"] += 1
                        continue
                    seen, known, c4, c5 = (counts_for_service[k] for k in
                                          ("server_spans", "known_status", "client_errors", "server_errors"))
                    stats["observed_4xx"] += c4
                    stats["observed_5xx"] += c5
                    if not known or known != seen:
                        stats["incomplete_service_windows"] += 1
                        continue
                    equivalent(known, row["quality"]["counts"]["trace_error_fraction"])
                    equivalent((c4 + c5) / known, row["features"]["trace_error_fraction"])
                    row["features"]["trace_error_fraction"] = c5 / known
                after = inference.analyze(only_5xx) if only_5xx != payload else before
                delta = compare(before, after)
                for signal in ("application", "r2"):
                    a, b = delta[signal]
                    stats[signal + "_alarms_original"] += a is True
                    stats[signal + "_alarms_5xx_only"] += b is True
                    stats[signal + "_decision_changes"] += a != b
                for row in delta["services"].values():
                    for field in ("error_alarm", "application_alarm", "model_alarm", "model_score"):
                        stats["service_" + field + "_changes"] += row[field][0] != row[field][1]
                windows.append({"index": archived["index"], "phase": phase, "asof_unix_ns": before["asof_unix_ns"],
                                "http_status_counts": counts, "decisions": delta})
                if sensitivity is None and phase == "healthy":
                    sensitivity = client_error_sensitivity(inference, payload, before, counts, run.name)
            sessions.append({"study": study.name, "run": run.name, "seal_sha256": record["capture_seal_sha256"],
                             "condition": saved["condition"], "archived_implementations": sorted(implementations),
                             "windows": windows})
    return {"schema": "bank-http-status-split-replay/1.0", "model_identities": inference.identities,
            "application_error_limits": inference.trace["error_limits"], "archive": totals, "sessions": sessions,
            "synthetic_client_error_sensitivity": sensitivity}


def client_error_sensitivity(inference, payload, before, counts, run):
    service = "bank-gateway"
    observed = counts[service]
    original = next(row for row in before["services"] if row["service"] == service)
    if (not observed or observed["known_status"] < 20 or observed["known_status"] != observed["server_spans"]
            or observed["client_errors"] or observed["server_errors"] or model_head(original)["alarm"] is not False
            or before["evidence"]["signals"]["application"] is not False):
        return None
    known = observed["known_status"]
    cases = []
    for count in (1, (known + 19) // 20, (known + 4) // 5, (known + 1) // 2):
        synthetic = deepcopy(payload)
        row = next(item for item in synthetic["services"] if item["service"] == service)
        row["features"]["trace_error_fraction"] = count / known
        changed = inference.analyze(synthetic)
        a = compare(changed, before)
        cases.append({"assumed_4xx": count, "known_status": known, "decisions": a})
    return {"run": run, "window_index": payload["window_index"], "service": service, "cases": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output path")
    result = evaluate(args.study)
    atomic_json(args.output, result)
    print(json.dumps(result["archive"], indent=2))
