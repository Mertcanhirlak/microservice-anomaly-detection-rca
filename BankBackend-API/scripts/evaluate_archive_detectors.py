"""Score two frozen detectors on the same sealed live requests."""

import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import joblib

from experiments.protocol import REPO, atomic_json
from ml_api.inference import FEATURES, FrozenInference, NS, system
from ml_live import validation as live
from ml_live.replay import equivalent
from scripts.evaluate_trace_sources import bound_run
from scripts import evaluate_window_trace_loss as trace_loss


METHODS = ("directional_robust", "reference_if")
WINDOW_SECONDS = 10
HTTP_ERROR = "trace_error_fraction"


def score_window(payload, recorded, inference, reference):
    actual = inference.analyze(payload)
    stored = recorded["response"]
    # An earlier API implementation can have served the same frozen scoring contracts.
    equivalent(actual, {**stored, "identities": {**stored["identities"], "implementation": actual["identities"]["implementation"]}})
    rows = {row["service"]: row["features"] for row in payload["services"]}
    heads = {method: {} for method in METHODS}
    for service in actual["services"]:
        name = service["service"]
        heads[METHODS[0]][name] = service["ml"]["heads"][METHODS[0]]
        eligible = service["quality"]["ml_eligible"]
        heads[METHODS[1]][name] = reference[name].predict_one(rows.get(name, {}), eligible)["heads"][METHODS[1]]
    return {method: {"alarm": system(row["alarm"] for row in guesses.values()),
                     "decided_services": sum(row["alarm"] is not None for row in guesses.values()), "services": guesses}
            for method, guesses in heads.items()}


def score_without_http_errors(payload, methods, models):
    features = {row["service"]: row["features"] for row in payload["services"]}
    result = {}
    for method, details in methods.items():
        scores_changed = 0
        outcomes = {}
        for service, actual in details["services"].items():
            values = features.get(service, {})
            if actual["score"] is None or not values.get(HTTP_ERROR):
                outcomes[service] = actual
                continue
            adjusted = models[method][service].predict_one({**values, HTTP_ERROR: 0.0}, True)["heads"][method]
            scores_changed += adjusted["score"] != actual["score"]
            outcomes[service] = adjusted
        result[method] = {"alarm": system(row["alarm"] for row in outcomes.values()), "scores_changed": scores_changed,
                          "services": outcomes}
    return result


def compare_session(study, state, session, inference, reference):
    live.require(state["audit"]["passed"] and all(state[key] == session[key] for key in
                 ("ordinal", "run_path", "capture_seal_sha256", "condition", "case")), "Session binding differs")
    run, manifest = bound_run({"run": session["run_path"], "seal_sha256": session["capture_seal_sha256"]})
    payloads = run / "live/requests.jsonl"
    equivalent(live.hashed(payloads), live.read(run / "checksums.json")["live/requests.jsonl"])
    windows, implementations = [], set()
    origin = manifest["measurement_start_unix_ns"]
    models = {METHODS[0]: inference.models, METHODS[1]: reference}
    for index, (sent, received, archived) in enumerate(zip(live.lines(payloads), live.lines(run / "live/responses.jsonl"),
                                                            session["windows"], strict=True)):
        payload, response = sent["payload"], received["response"]
        end = origin + (index + 1) * WINDOW_SECONDS * NS
        delivery = int(received["delivered_unix_ns"])
        live.require(payload["window_index"] == archived["index"] == index and int(response["asof_unix_ns"]) == end
                     and end == archived["end_unix_ns"] and delivery == archived["delivered_unix_ns"] and delivery >= end,
                     "Archive delivery or window boundary differs")
        methods = score_window(payload, received, inference, reference)
        equivalent(methods[METHODS[0]]["alarm"], archived["signals"]["r2"])
        implementations.add(response["identities"]["implementation"])
        phase = archived["phase"]
        window = {"index": index, "phase": phase, "archived_delivery_unix_ns": str(delivery), "methods": methods}
        if phase == "intervention":
            window["without_http_errors"] = score_without_http_errors(payload, methods, models)
        windows.append(window)
    receipt = session.get("receipt_hit_range_unix_ns")
    return {"study": study, "run": run.name, "condition": session["condition"], "target": session["case"]["target"],
            "mix": session["case"]["mix"], "capture_seal_sha256": session["capture_seal_sha256"],
            "archived_implementations": sorted(implementations),
            "first_confirmed_hit_unix_ns": str(receipt[0]) if receipt else None, "windows": windows}


def summarize(sessions, method):
    healthy, intervention = Counter(), Counter()
    episodes = 0
    events = []
    for session in sessions:
        sustained = False
        first = None
        for window in session["windows"]:
            guess = window["methods"][method]
            phase = window["phase"]
            alarm = guess["alarm"]
            if phase in ("healthy", "intervention"):
                counts = healthy if phase == "healthy" else intervention
                counts["windows"] += 1
                counts["alarms"] += alarm is True
                counts["decided_windows"] += alarm is not None
                counts["decided_service_windows"] += guess["decided_services"]
                counts["service_windows"] += len(guess["services"])
            if phase == "intervention" and alarm is True and first is None:
                first = window
            if phase == "healthy" and alarm is True:
                episodes += not sustained
                sustained = True
            else:
                sustained = False
        if session["condition"] == "treatment":
            first_hit = session["first_confirmed_hit_unix_ns"]
            live.require(first_hit is not None, "Treatment session has no verified first hit")
            delay = (int(first["archived_delivery_unix_ns"]) - int(first_hit)) / NS if first else None
            live.require(delay is None or delay >= 0, "Alarm was delivered before the first confirmed hit")
            events.append({"run": session["run"], "target": session["target"], "mix": session["mix"],
                           "first_alarm_window": first["index"] if first else None, "archived_delivery_delay_seconds": delay})
    measured = [row["archived_delivery_delay_seconds"] for row in events if row["first_alarm_window"] is not None]
    hours = healthy["windows"] * WINDOW_SECONDS / 3600
    fields = ("windows", "alarms", "decided_windows", "decided_service_windows", "service_windows")
    return {"events": len(events), "events_detected": len(measured), "event_details": events,
            "healthy": {field: healthy[field] for field in fields},
            "intervention": {field: intervention[field] for field in fields},
            "healthy_episodes": episodes, "healthy_episodes_per_hour": episodes / hours if hours else None,
            "median_archived_delivery_delay_seconds": median(measured) if measured else None}


def summarize_without_http_errors(sessions, method):
    events = 0
    counters = Counter()
    for session in sessions:
        adjusted_alarms = []
        for window in session["windows"]:
            if "without_http_errors" not in window:
                continue
            actual, adjusted = window["methods"][method], window["without_http_errors"][method]
            counters["windows"] += 1
            counters["score_changes"] += adjusted["scores_changed"]
            counters["system_decision_changes"] += actual["alarm"] is not adjusted["alarm"]
            counters["actual_alarm_windows"] += actual["alarm"] is True
            counters["adjusted_alarm_windows"] += adjusted["alarm"] is True
            adjusted_alarms.append(adjusted["alarm"])
        events += session["condition"] == "treatment" and any(alarm is True for alarm in adjusted_alarms)
    return {**counters, "adjusted_events_detected": events}


def evaluate(paths):
    inference = FrozenInference()
    equivalent(inference.contract["method"], METHODS[0])
    manifest = live.read(inference.bundle / "manifest.json")
    artifact = inference.bundle / "models.joblib"
    model_sha = manifest["outputs_sha256"]["models.joblib"]
    equivalent(live.hashed(artifact), model_sha)
    # Both the contract and the bundle verifier in FrozenInference have checked this local artifact.
    models = joblib.load(artifact)
    reference, used_features = {}, {}
    for row in manifest["services"]:
        service = row["service"]
        declared = next(model for model in row["models"] if model["method"] == METHODS[1])
        model = models[service, METHODS[1]]
        equivalent((model.method, tuple(model.names), model.threshold), (METHODS[1], FEATURES, declared["threshold"]))
        equivalent(model.metadata()["used_features"], declared["used_features"])
        reference[service] = model
        used_features[service] = declared["used_features"]

    studies, sessions = {}, []
    for path in paths:
        study, binding, state, archived = trace_loss.load_study(path)
        live.require(study not in studies, "Duplicate study")
        studies[study] = binding
        for record, session in zip(state, archived, strict=True):
            if session["case"]["target"] in trace_loss.TARGETS and session["case"]["kind"] == "error":
                sessions.append(compare_session(study, record, session, inference, reference))
    live.require(any(row["condition"] == "control" for row in sessions)
                 and any(row["condition"] == "treatment" for row in sessions), "A matched Account or Risk HTTP cohort is required")
    profile = {mix: {method: summarize([row for row in sessions if row["mix"] == mix], method)
                     for method in METHODS} for mix in sorted({row["mix"] for row in sessions})}
    return {"schema": "bank-frozen-detector-replay/1.0", "scope": "archived development pilot",
            "studies": studies, "identities": inference.identities, "window_seconds": WINDOW_SECONDS,
            "model_methods": METHODS, "training_performed": False,
            "source_sha256": live.hashed(Path(__file__).resolve()), "archive_reader_sha256": live.hashed(trace_loss.__file__),
            "models_sha256": model_sha, "reference_if_used_features": used_features,
            "summary": {method: summarize(sessions, method) for method in METHODS}, "by_profile": profile,
            "without_http_errors": {method: summarize_without_http_errors(sessions, method) for method in METHODS},
            "sessions": sessions}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    seal = args.output.with_name(args.output.stem + "-seal.json")
    if args.output.exists() or seal.exists():
        parser.error("Choose a fresh output and seal path")
    document = evaluate(args.study)
    atomic_json(args.output, document)
    atomic_json(seal, {"evaluation_sha256": live.hashed(args.output)})
    print(json.dumps(document["summary"], indent=2))
