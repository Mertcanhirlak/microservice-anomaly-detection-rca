"""Score the sealed CPU study with frozen r2 and a severity-ranking reference."""

from collections import Counter, defaultdict
from math import isclose
from pathlib import Path
import json

import joblib

from experiments import cpu_study as study
from experiments.campaign_processing import verify_processed
from experiments.collection_campaign import file_hash, read, require
from experiments.matched_pilot import BUNDLE, model_binding
from experiments.protocol import atomic_json
from ml_models import two_day_inputs as inputs, two_day_study as r2
from ml_models.evaluation import counts, system_decision
from ml_models.study import utc

METHOD = "directional_robust"
SCHEMA = "bank-cpu-study-evaluation/1.0"


def phase(label, window, apply_started):
    if label["healthy_control"]:
        return "healthy_control"
    start, end = label["inject_start_unix_ns"], label["inject_end_unix_ns"]
    begin, finish = window["window_start_unix_ns"], window["asof_unix_ns"]
    if finish <= apply_started:
        return "pre_injection"
    if start <= begin and finish <= end:
        return "injection_overlap"
    return "recovery_unknown" if begin >= end else "boundary_unknown"


def rank(group, target, services):
    scores = {}
    for row in group:
        head = row["heads"][METHOD]
        if head["score"] is not None and head["threshold"] > 0:
            scores[row["service"]] = head["score"] / head["threshold"]
    if set(scores) != set(services):
        return None
    value = scores[target]
    tied = [s for s, v in scores.items() if isclose(v, value, rel_tol=1e-12, abs_tol=1e-12)]
    first = 1 + sum(v > value and s not in tied for s, v in scores.items())
    return {"best_rank": first, "worst_rank": first + len(tied) - 1, "unique_top1": first == 1 and len(tied) == 1,
        "scores": scores}


def evaluate(path):
    path = study.plan_path(path)
    checked = study.verify(path)
    require(checked["status"] == "completed" and not checked["check_only"], "CPU evaluation needs the complete matched package")
    output = r2.model_path(r2.MODELS / (path.name + "-evaluation"))
    dataset = study.OUTPUTS / path.name
    verify_processed(dataset)
    plan, collection = read(path / "study.json"), read(path / "collection.json")
    processing = read(dataset / "processing.json")
    selected = [r for r in collection["sessions"] if r["passed"]]
    require(processing["source"]["fingerprint"] == plan["source"]["fingerprint"] and
        set(processing["selected_runs"]) == {r["run_path"] for r in selected}, "Prepared CPU selection differs")
    require(model_binding() == plan["model"], "The frozen r2 model differs")
    if output.exists():
        record = inputs.verify_files(output, SCHEMA, "completed")
        require(record["processing_sha256"] == file_hash(dataset / "processing.json") and
            record["collection_sha256"] == file_hash(path / "collection.json") and
            record["model_manifest_sha256"] == file_hash(BUNDLE / "manifest.json"), "Existing CPU evaluation binding differs")
        return {"evaluation": str(output), "metrics": str(output / "metrics.json"), "predictions": record["predictions"]}

    features = dataset / "features"
    services = read(features / "manifest.json")["policy"]["bank_services"]
    run_by_id = {"bank:" + read(Path(r["run_path"]) / "manifest.json")["run_id"]: r for r in selected}
    ids = sorted(run_by_id)
    with inputs.owner("evaluate_cpu_quota_study", output):
        output.mkdir()
        record = {"schema": SCHEMA, "status": "scoring", "started_at_utc": utc(), "study": str(path),
            "collection_sha256": file_hash(path / "collection.json"), "processing_sha256": file_hash(dataset / "processing.json"),
            "model_manifest_sha256": file_hash(BUNDLE / "manifest.json"), "scorer_sha256": file_hash(Path(__file__)),
            "model_refit": False, "final_blind_test": False}
        atomic_json(output / "manifest.json", record)
        try:
            models = joblib.load(BUNDLE / "models.joblib")
            predictions = []
            for service in services:
                rows = r2.numeric_rows(features, service, ids)
                require(all(w["partition"] == "development_only" for w, _ in rows), "CPU scoring role differs")
                predictions.extend(r2.predict_batch(models[(service, METHOD)], rows))
            require(len(predictions) == len(ids) * 21 * len(services), "CPU prediction inventory differs")
            with (output / "predictions.jsonl").open("x", encoding="utf-8") as stream:
                for row in predictions:
                    stream.write(json.dumps(row, allow_nan=False) + "\n")

            labels = [json.loads(line) for line in (features / "evaluation-labels.jsonl").read_text(encoding="utf-8").splitlines()]
            index = {inputs.identity(row): row for row in labels}
            require(len(index) == len(labels) == len(predictions) and {inputs.identity(r) for r in predictions} == set(index), "CPU labels differ")
            evidence = {}
            for sid, row in run_by_id.items():
                if row["condition"] == "treatment":
                    evidence[sid] = read(Path(row["run_path"]) / "labels/fault-receipt.json")
            groups = defaultdict(list)
            for row in predictions:
                groups[(row["session_id"], row["window_index"])].append(row)
            sessions = defaultdict(list)
            for (sid, ordinal), group in sorted(groups.items()):
                require(len(group) == len(services) and {r["service"] for r in group} == set(services), "Incomplete CPU system window")
                label = index[inputs.identity(group[0])]
                row = run_by_id[sid]
                receipt = evidence.get(sid, {})
                require(label["partition"] == "development_only" and label["healthy_control"] == (row["condition"] == "control"), "CPU evaluation role/condition differs")
                if receipt:
                    require(label["root_service"] == row["case"]["target"] and
                        label["inject_start_unix_ns"] == receipt["active"]["observed_unix_ns"] and
                        label["inject_end_unix_ns"] == receipt["release_started_unix_ns"], "CPU label interval differs")
                current = phase(label, group[0], receipt.get("apply_started_unix_ns"))
                ranking = rank(group, row["case"]["target"], services) if current == "injection_overlap" else None
                sessions[sid].append({"window_index": ordinal, "phase": current,
                    "alarm": system_decision(group, services), "asof_unix_ns": group[0]["asof_unix_ns"], "root_rank": ranking})
            details = []
            for sid, windows in sessions.items():
                row = run_by_id[sid]
                healthy = row["condition"] == "control"
                alarms = [w for w in windows if w["phase"] == "injection_overlap" and w["alarm"] is True]
                if not healthy:
                    require(sum(w["phase"] == "injection_overlap" for w in windows) >= 7, "Too few fully exposed CPU windows")
                first = alarms[0] if alarms else None
                details.append({"session": sid, "ordinal": row["ordinal"], "pair_id": row["pair_id"], "case": row["case"],
                    "condition": row["condition"], "system": counts(windows), "windows": windows,
                    "first_alarm_delay_seconds": (first["asof_unix_ns"] - evidence[sid]["active"]["observed_unix_ns"])/1e9 if first else None,
                    "first_alarm_root_rank": first["root_rank"] if first else None,
                    "clean_event_detected": bool(first and all(w["alarm"] is False for w in windows if w["phase"] == "pre_injection"))})
            cases = []
            for target, dose in sorted({(d["case"]["target"], d["case"]["dose"]) for d in details}):
                subset = [d for d in details if (d["case"]["target"], d["case"]["dose"]) == (target, dose)]
                faults = [d for d in subset if d["condition"] == "treatment"]
                ranks = [d["first_alarm_root_rank"] for d in faults if d["first_alarm_root_rank"] is not None]
                cases.append({"target": target, "dose": dose, "pairs": len(faults),
                    "fault_events_detected": sum(d["first_alarm_delay_seconds"] is not None for d in faults),
                    "clean_events": sum(d["clean_event_detected"] for d in faults),
                    "events_ranked_at_first_alarm": len(ranks), "unique_top1_events": sum(r["unique_top1"] for r in ranks),
                    "events_root_within_top2_including_ties": sum(r["worst_rank"] <= 2 for r in ranks),
                    "system": counts([w for d in subset for w in d["windows"]])})
            phases = Counter(w["phase"] for ws in sessions.values() for w in ws)
            atomic_json(output / "metrics.json", {"method": METHOD, "cases": cases, "phases": dict(phases),
                "sessions": sorted(details, key=lambda d: d["ordinal"]), "paired_request_contrasts": read(dataset / "quality.json")["paired_observations"],
                "ranking_reference": "r2 score divided by its own service threshold; ranks require all five scores, and exclude ties from unique top-1",
                "event_time_only": True, "final_blind_test": False})
            record.update(status="completed", finished_at_utc=utc(), predictions=len(predictions))
            inputs.finish(output, record)
        except BaseException as error:
            record.update(status="failed", error=str(error))
            atomic_json(output / "manifest.json", record)
            raise
    inputs.verify_files(output, SCHEMA, "completed")
    return {"evaluation": str(output), "metrics": str(output / "metrics.json"), "predictions": len(predictions)}
