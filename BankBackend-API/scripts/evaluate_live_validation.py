"""Score sealed live decisions against separately recorded intervention times."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.engine import validate
from experiments.protocol import REPO, atomic_json, percentile
from ml_live.validation import confined, hashed, lines, read, require

NS = 10**9
SIGNALS = ("r2", "application", "calibrated_pressure", "cpu_supported_application", "cpu_supported_r2")
SOURCE_FIELDS = {"calibrated_pressure": "cpu_source_candidate", "cpu_supported_application": "application_source_candidate",
                 "cpu_supported_r2": "ml_source_candidate"}


def phase(start, end, observation):
    if observation is None or end <= observation["apply_started_unix_ns"]:
        return "healthy"
    if start >= observation["active"]["observed_unix_ns"] and end <= observation["release_started_unix_ns"]:
        return "intervention"
    if start >= observation["restored"]["observed_unix_ns"]:
        return "recovery"
    return "boundary"


def score_session(study, registered, row, identities):
    ordinal = row["ordinal"]
    run = Path(row["run_path"]).resolve()
    require(run.is_relative_to((REPO / "experiments/runs").resolve()), "Unexpected capture path")
    require(row["audit"]["passed"] and all(row[key] == value for key, value in registered.items()), "Session differs from registration")
    require(hashed(run / "seal.json") == row["capture_seal_sha256"] and validate(run)["quality_passed"], "Capture failed integrity or quality")
    require(hashed(study / f"session-{ordinal:03d}.json") == row["config_sha256"], "Session configuration changed")
    manifest = read(run / "manifest.json")
    origin = manifest["measurement_start_unix_ns"]
    observation = read(run / "labels/cpu-observation.json") if row["condition"] == "treatment" else None
    if observation is not None:
        require(observation["status"] == "completed" and observation["target"] == row["case"]["target"], "Intervention receipt differs")
    windows = []
    expected = manifest["config"]["duration_seconds"] // 10
    for index, entry in enumerate(lines(run / "live/responses.jsonl")):
        response = entry["response"]
        start, end, delivered = (int(response["window_start_unix_ns"]), int(response["asof_unix_ns"]), int(entry["delivered_unix_ns"]))
        require(response["identities"] == identities and response["window_index"] == index
                and start == origin + index * 10 * NS and end == start + 10 * NS and delivered >= end,
                "Unexpected response binding or timeline")
        evidence = response["evidence"]
        windows.append({"index": index, "phase": phase(start, end, observation), "end_unix_ns": end,
                        "delivered_unix_ns": delivered, "signals": {name: evidence["signals"][name] for name in SIGNALS},
                        "sources": {name: evidence[field] for name, field in SOURCE_FIELDS.items()}})
    require(len(windows) == expected, "Incomplete live window inventory")
    window = manifest["config"]["comparison_window"]
    low, high = window["start_seconds"] * NS, (window["start_seconds"] + window["duration_seconds"]) * NS
    requests = [r for r in lines(run / "requests.jsonl") if low <= r["offset_ns"] < high]
    require(requests and all(r["outcome"] == "http" for r in requests), "Comparison interval has incomplete HTTP outcomes")
    first = {}
    if observation is not None:
        active = observation["active"]["observed_unix_ns"]
        for name in SIGNALS:
            hit = next((w for w in windows if w["phase"] == "intervention" and w["signals"][name] is True), None)
            first[name] = ({"index": hit["index"], "window_delay_s": (hit["end_unix_ns"] - active) / NS,
                            "delivery_delay_s": (hit["delivered_unix_ns"] - active) / NS,
                            "source_candidate": hit["sources"].get(name)} if hit else None)
    return {"ordinal": ordinal, "pair_id": row["pair_id"], "target": row["case"]["target"], "condition": row["condition"],
            "run": str(run), "seal_sha256": row["capture_seal_sha256"], "first_intervention_alarm": first,
            "comparison_requests": len(requests), "comparison_p95_ms": percentile([r["latency_ns"] / 10**6 for r in requests], .95),
            "comparison_errors": sum(r["http_status"] != 200 for r in requests), "windows": windows}


def evaluate(study):
    study = confined(study)
    plan, state, review = [read(study / name) for name in ("protocol.json", "state.json", "review.json")]
    protocol_sha, state_sha, review_sha = [hashed(study / name) for name in ("protocol.json", "state.json", "review.json")]
    state_seal = read(study / "state-seal.json")
    require(protocol_sha == read(study / "protocol-seal.json")["protocol_sha256"] == state_seal["protocol_sha256"] == review["protocol_sha256"]
            and state_sha == state_seal["state_sha256"] == review["state_sha256"]
            and review_sha == read(study / "review-seal.json")["review_sha256"], "Study seals differ")
    require(state["status"] == "completed" and review["passed"] and len(state["sessions"]) == len(plan["rows"]), "Study did not pass")
    startup = score_session(study, plan["startup_check"], state["startup_check"], plan["identities"])
    sessions = [score_session(study, registered, row, plan["identities"]) for registered, row in zip(plan["rows"], state["sessions"])]
    pairs = []
    for pair in dict.fromkeys(s["pair_id"] for s in sessions):
        matched = {s["condition"]: s for s in sessions if s["pair_id"] == pair}
        control, treatment = matched["control"], matched["treatment"]
        require(control["comparison_requests"] == treatment["comparison_requests"], "Matched request counts differ")
        ratio = treatment["comparison_p95_ms"] / control["comparison_p95_ms"]
        error_fraction = treatment["comparison_errors"] / treatment["comparison_requests"]
        pairs.append({"target": control["target"], "pair_id": pair, "control_p95_ms": control["comparison_p95_ms"],
                      "treatment_p95_ms": treatment["comparison_p95_ms"], "latency_ratio": ratio, "treatment_error_fraction": error_fraction,
                      "application_effect": (treatment["comparison_p95_ms"] >= 250 and ratio >= 2) or error_fraction >= .01,
                      "first_intervention_alarm": treatment["first_intervention_alarm"]})
    windows = [w for s in sessions for w in s["windows"]]
    counts = {kind: {name: dict(Counter("unknown" if w["signals"][name] is None else "alarm" if w["signals"][name] else "clear"
                                       for w in windows if w["phase"] == kind)) for name in SIGNALS}
              for kind in ("healthy", "intervention", "boundary", "recovery")}
    return {"schema": "bank-live-phase-evaluation/1.0", "scope": "development", "study": str(study),
            "protocol_sha256": protocol_sha, "state_sha256": state_sha, "review_sha256": review_sha,
            "evaluator_sha256": hashed(__file__), "identities": plan["identities"], "startup": startup,
            "sessions": sessions, "pairs": pairs, "counts": counts}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    require(output.is_relative_to((REPO.parent / "validation").resolve()) and not output.exists(), "Choose a fresh output under validation")
    result = evaluate(args.study)
    atomic_json(output, result)
    print(json.dumps({"output": str(output), "pairs": result["pairs"], "counts": result["counts"]}))
