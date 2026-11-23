"""Combine the registered live repeats and replay fixed missing-input scenarios."""

from copy import deepcopy
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.protocol import REPO, atomic_json
from ml_api.inference import FrozenInference
from ml_live.replay import equivalent
from ml_live.validation import confined, hashed, lines, read, require
from scripts.evaluate_live_validation import SIGNALS, SOURCE_FIELDS

ROOT = REPO.parent
DIRECTORY = ROOT / "validation/ml-live-performance-20261108"
MODES = ("complete", "no_docker_cpu_counters", "missing_account_telemetry", "missing_transfer_telemetry")
MISSING_SERVICE = {"missing_account_telemetry": "bank-account", "missing_transfer_telemetry": "bank-transfer"}


def load_package(study, evaluation, protocol_sha, identities, scorer_sha):
    study = confined(study)
    summary = read(evaluation)
    state, review = read(study / "state.json"), read(study / "review.json")
    require(summary["protocol_sha256"] == protocol_sha == hashed(study / "protocol.json")
            and summary["state_sha256"] == hashed(study / "state.json") == read(study / "state-seal.json")["state_sha256"]
            and summary["review_sha256"] == hashed(study / "review.json") == read(study / "review-seal.json")["review_sha256"]
            and Path(summary["study"]).resolve() == study and summary["evaluator_sha256"] == scorer_sha
            and summary["identities"] == identities and state["status"] == "completed" and review["passed"], "Evaluation binding differs")
    require(len(summary["sessions"]) == len(state["sessions"]) == 4, "Expected four main sessions")
    for session, saved in zip(summary["sessions"], state["sessions"]):
        require(session["ordinal"] == saved["ordinal"] and session["seal_sha256"] == saved["capture_seal_sha256"]
                and Path(session["run"]).resolve() == Path(saved["run_path"]).resolve() and saved["audit"]["passed"],
                "Accepted session binding differs")
    return summary


def mask(request, mode):
    masked = deepcopy(request)
    if mode == "no_docker_cpu_counters":
        for service in masked["services"]:
            service.pop("cpu", None)
    else:
        masked["services"] = [row for row in masked["services"] if row["service"] != MISSING_SERVICE[mode]]
    return masked


def replay_session(engine, session):
    run = Path(session["run"]).resolve()
    require(run.is_relative_to((REPO / "experiments/runs").resolve()), "Capture outside run directory")
    seal = read(run / "seal.json")
    require(hashed(run / "seal.json") == session["seal_sha256"]
            and hashed(run / "checksums.json") == seal["checksums_sha256"], "Run seal differs")
    checksums = read(run / "checksums.json")
    inputs = ("live/requests.jsonl", "live/responses.jsonl")
    require(all(hashed(run / name) == checksums[name] for name in inputs), "Replay inputs changed")
    requests, responses = (list(lines(run / name)) for name in inputs)
    results = {mode: [] for mode in MODES}
    for window, request, response in zip(session["windows"], requests, responses, strict=True):
        payload = request["payload"]
        require(payload["window_index"] == window["index"], "Replay window index differs")
        baseline = engine.analyze(payload)
        equivalent(baseline, response["response"])
        equivalent(baseline["evidence"]["signals"], window["signals"])
        for mode in MODES:
            evidence = baseline["evidence"] if mode == "complete" else engine.analyze(mask(payload, mode))["evidence"]
            results[mode].append({"index": window["index"], "phase": window["phase"], "signals": evidence["signals"],
                                  "sources": {key: evidence[field] for key, field in SOURCE_FIELDS.items()}})
    return results


def summarize(sessions):
    windows = [window for session in sessions for window in session["windows"]]
    counts = {}
    for phase in ("healthy", "intervention", "boundary", "recovery"):
        selected = [w for w in windows if w["phase"] == phase]
        counts[phase] = {signal: {"alarm": sum(w["signals"][signal] is True for w in selected),
                                  "clear": sum(w["signals"][signal] is False for w in selected),
                                  "unknown": sum(w["signals"][signal] is None for w in selected)} for signal in SIGNALS}
    events = {}
    for signal in SIGNALS:
        outcomes = []
        for session in sessions:
            if session["condition"] != "treatment":
                continue
            observed = [w for w in session["windows"] if w["phase"] == "intervention"]
            first = next((w for w in observed if w["signals"][signal] is True), None)
            outcomes.append({"package": session["package"], "target": session["target"],
                             "first_alarm_window": first["index"] if first else None,
                             "any_decision": any(w["signals"][signal] is not None for w in observed),
                             "source_candidate": first["sources"].get(signal) if first else None})
        events[signal] = {"detected": sum(r["first_alarm_window"] is not None for r in outcomes),
                          "unknown": sum(not r["any_decision"] for r in outcomes),
                          "correct_source_on_first_alarm": sum(r["source_candidate"] == r["target"] for r in outcomes)
                            if signal in SOURCE_FIELDS else None, "outcomes": outcomes}
    return {"counts": counts, "events": events}


def main():
    registration, amendment = (DIRECTORY / name for name in ("registration.json", "b-direct-amendment.json"))
    registered, change = read(registration), read(amendment)
    require(hashed(registration) == read(DIRECTORY / "registration-seal.json")["registration_sha256"] == change["registration_sha256"]
            and hashed(amendment) == read(DIRECTORY / "b-direct-amendment-seal.json")["amendment_sha256"], "Registration binding differs")
    a, b = registered["packages"]
    require(b["protocol_sha256"] == change["original_protocol_sha256"], "Amended B differs from registration")
    scorer = registered["evaluator"]
    require(hashed(ROOT / scorer["path"]) == scorer["sha256"], "Registered evaluator changed")
    engine = FrozenInference()
    require(engine.identities == registered["identities"], "Frozen inference differs")
    inputs = {"A": (ROOT / a["study"], a["protocol_sha256"]), "B": (ROOT / change["study"], change["protocol_sha256"])}
    combined = {mode: [] for mode in MODES}
    pairs, evaluation_hashes = [], {}
    for package, (study, protocol_sha) in inputs.items():
        evaluation = DIRECTORY / f"package-{package.lower()}-evaluation.json"
        doc = load_package(study, evaluation, protocol_sha, engine.identities, scorer["sha256"])
        evaluation_hashes[package] = hashed(evaluation)
        pairs.extend({"package": package, **pair} for pair in doc["pairs"])
        for session in doc["sessions"]:
            for mode, windows in replay_session(engine, session).items():
                combined[mode].append({"package": package, "ordinal": session["ordinal"], "target": session["target"],
                                       "condition": session["condition"], "windows": windows})
    results = {mode: {**summarize(sessions), "sessions": sessions} for mode, sessions in combined.items()}
    healthy = results["complete"]["counts"]["healthy"]["r2"]
    require(sum(healthy.values()) == 108 and sum(len(s["windows"]) for s in combined["complete"]) == 168,
            "Combined evaluation inventory differs")
    output = DIRECTORY / "combined-evaluation.json"
    require(not output.exists(), "Preserve existing combined evaluation")
    atomic_json(output, {"schema": "bank-live-repeat-evaluation/1.0", "scope": "development and offline telemetry ablation",
                         "identities": engine.identities, "pairs": pairs, "registration_sha256": hashed(registration),
                         "amendment_sha256": hashed(amendment), "evaluation_sha256": evaluation_hashes,
                         "implementation_sha256": hashed(__file__), "results": results})
    atomic_json(output.with_name("combined-evaluation-seal.json"), {"combined_evaluation_sha256": hashed(output)})
    print(json.dumps({"pairs": pairs, "summary": {mode: {"counts": r["counts"],
                      "events": {s: {k: v for k, v in e.items() if k != "outcomes"} for s, e in r["events"].items()}}
                      for mode, r in results.items()}}))


if __name__ == "__main__":
    main()
