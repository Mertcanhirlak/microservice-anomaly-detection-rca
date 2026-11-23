"""Evaluate a causal-window trace ranking against the sealed live repeats."""

from collections import Counter, defaultdict
import json
from math import isclose
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.protocol import REPO, SERVICES, atomic_json, percentile
from ml_live.normalize import records
from ml_live.stream import WIDTH, WindowStream
from ml_live.validation import hashed, lines, read, require

DATA = REPO.parent / "validation/ml-live-performance-20261108"
POLICY = REPO / "ml_data/feature_policy.json"
REFERENCE_MIN = 20
WINDOW_MIN = 5
MIN_RATIO = 2
PRIOR_BONUS = .2
MAX_PRIOR = 2
TRACE_METHODS = ("elapsed", "local", "local_with_time")


def bound_run(session):
    run = Path(session["run"]).resolve()
    require(run.is_relative_to((REPO / "experiments/runs").resolve()), "Unexpected run path")
    seal = read(run / "seal.json")
    require(hashed(run / "seal.json") == session["seal_sha256"] and hashed(run / "manifest.json") == seal["manifest_sha256"]
            and hashed(run / "checksums.json") == seal["checksums_sha256"], "Run seal differs")
    checksums = read(run / "checksums.json")
    require(all(hashed(run / name) == checksums[name] for name in ("live/input-journal.jsonl", "live/responses.jsonl")), "Trace replay inputs changed")
    return run, read(run / "manifest.json")


def workload(config):
    return config["workload_family"], config["workload_mix"]


def closed_spans(run, origin, count):
    seen = {}
    closed = 0
    for entry in lines(run / "live/input-journal.jsonl"):
        if entry["kind"] == "document" and entry["signal"] == "traces":
            for row in records(entry["document"], "traces"):
                key = row["trace_id"], row["span_id"]
                require(key not in seen or seen[key] == row, "Conflicting trace span")
                seen[key] = row
        elif entry["kind"] == "close":
            require(entry["window_index"] == closed, "Invalid trace closure order")
            end = origin + (closed + 1) * WIDTH
            # Event-time cutoff and arrival order are separate constraints.
            yield {key: row for key, row in seen.items() if WindowStream.event_time("traces", row) <= end}
            closed += 1
    require(closed == count, "Unexpected number of trace windows")


def interval_union(intervals):
    covered, end = 0, 0
    for left, right in sorted(intervals):
        if right > max(left, end):
            covered += right - max(left, end)
            end = right
    return covered


def window_evidence(spans, start, end, scope, missing=None):
    visible = {key: row for key, row in spans.items() if row["service"] != missing}
    servers = {key: row for key, row in visible.items() if row["kind"] == 2 and row["scope_name"] == scope
               and start < WindowStream.event_time("traces", row) <= end}
    traces = {key[0] for key in servers}
    calls = defaultdict(list)
    edges = Counter()
    for key, row in servers.items():
        caller = visible.get((key[0], row["parent_span_id"]))
        if caller and caller["kind"] == 3 and caller["service"] != row["service"]:
            edges[caller["service"], row["service"]] += 1
    for (trace, _), row in visible.items():
        if trace not in traces or row["kind"] != 3:
            continue
        parent = row["parent_span_id"]
        visited = set()
        while parent and parent not in visited:
            visited.add(parent)
            key = trace, parent
            owner = visible.get(key)
            if not owner or owner["service"] != row["service"]:
                break
            if key in servers:
                left = max(owner["start_unix_ns"], row["start_unix_ns"])
                right = min(WindowStream.event_time("traces", owner), WindowStream.event_time("traces", row))
                if left < right:
                    calls[key].append((left, right))
                break
            parent = owner["parent_span_id"]
    samples = defaultdict(list)
    for key, row in servers.items():
        elapsed = row["duration_ns"]
        require(elapsed >= 0, "Negative server span duration")
        samples[row["service"], row["operation"]].append((elapsed, elapsed - interval_union(calls[key])))
    return samples, edges


def ranks(samples, edges, reference, prior_streaks):
    values = {method: {} for method in TRACE_METHODS}
    observed = {service for service, _ in samples}
    connected = {service for edge in edges for service in edge}
    for key, durations in samples.items():
        if len(durations) < WINDOW_MIN or key not in reference:
            continue
        for index, method in enumerate(("elapsed", "local")):
            score = percentile([d[index] for d in durations], .95) / reference[key][index]
            if score >= MIN_RATIO:
                service = key[0]
                values[method][service] = max(score, values[method].get(service, 0))
    streaks = {service: prior_streaks.get(service, 0) + 1 for service in values["local"]}
    values["local_with_time"] = {service: score * (1 + PRIOR_BONUS * min(streaks[service] - 1, MAX_PRIOR))
                                 for service, score in values["local"].items()}
    return {method: decision(scores, SERVICES - observed, connected) for method, scores in values.items()}, streaks


def decision(scores, missing, connected):
    order = sorted(scores, key=lambda service: (-scores[service], service))
    status = "incomplete" if missing else "weak_evidence"
    candidate = None
    if order and not missing:
        top = order[0]
        if len(order) > 1 and isclose(scores[top], scores[order[1]], rel_tol=1e-12):
            status = "tied"
        elif top not in connected:
            status = "unlinked"
        else:
            candidate, status = top, "unique"
    return {"candidate": candidate, "status": status, "order": order, "scores": scores, "missing_services": sorted(missing)}


def build_reference(pilot, scope):
    references = {}
    for session in pilot["sessions"]:
        if session["condition"] != "control":
            continue
        run, manifest = bound_run(session)
        origin = manifest["measurement_start_unix_ns"]
        durations = defaultdict(list)
        for index, spans in enumerate(closed_spans(run, origin, len(session["windows"]))):
            start = origin + index * WIDTH
            samples, _ = window_evidence(spans, start, start + WIDTH, scope)
            for key, values in samples.items():
                durations[key].extend(values)
        key = workload(manifest["config"])
        require(key not in references, "Duplicate workload reference")
        references[key] = {route: tuple(max(1, percentile([v[i] for v in values], .95)) for i in (0, 1))
                           for route, values in durations.items() if len(values) >= REFERENCE_MIN}
    require(len(references) == 2 and all(references.values()), "Missing workload references")
    return references


def analyze_session(session, variants, references, scope):
    run, manifest = bound_run(session)
    origin = manifest["measurement_start_unix_ns"]
    reference = references[workload(manifest["config"])]
    responses = list(lines(run / "live/responses.jsonl"))
    modes = {"complete": None, "no_docker_cpu_counters": None,
             "missing_account_telemetry": "bank-account", "missing_transfer_telemetry": "bank-transfer"}
    streaks = {missing: {} for missing in set(modes.values())}
    output = {mode: [] for mode in modes}
    for index, spans in enumerate(closed_spans(run, origin, len(session["windows"]))):
        start = origin + index * WIDTH
        decisions = {}
        for missing in streaks:
            samples, edges = window_evidence(spans, start, start + WIDTH, scope, missing)
            decisions[missing], streaks[missing] = ranks(samples, edges, reference, streaks[missing])
        response = responses[index]["response"]
        require(response["window_index"] == index, "Response window differs")
        for mode, missing in modes.items():
            recorded = variants[mode][index]
            require(recorded["index"] == index and recorded["phase"] == session["windows"][index]["phase"], "Window label differs")
            scores = {}
            for row in response["services"]:
                head = row["ml"]["heads"]["directional_robust"]
                if row["service"] != missing and head["score"] is not None and head["threshold"] > 0:
                    scores[row["service"]] = head["score"] / head["threshold"]
            methods = {**decisions[missing], "r2_score": decision(scores, SERVICES - scores.keys(), SERVICES),
                       "cpu": {"candidate": recorded["sources"]["calibrated_pressure"]}}
            output[mode].append({"index": index, "phase": recorded["phase"], "application_alarm": recorded["signals"]["application"],
                                 "methods": methods})
    return output


def main():
    combined_path = DATA / "combined-evaluation.json"
    combined = read(combined_path)
    require(hashed(combined_path) == read(DATA / "combined-evaluation-seal.json")["combined_evaluation_sha256"], "Combined evaluation changed")
    registration_path = DATA / "registration.json"
    registration = read(registration_path)
    require(hashed(registration_path) == combined["registration_sha256"], "Registration changed")
    pilot_path = REPO.parent / registration["pilot"]["evaluation"]
    require(hashed(pilot_path) == registration["pilot"]["evaluation_sha256"], "Calibration pilot changed")
    scope = read(POLICY)["bank_server_scope"]
    references = build_reference(read(pilot_path), scope)
    measured = combined["results"]
    runs, event_results = [], defaultdict(list)
    for package in ("A", "B"):
        evaluation = DATA / f"package-{package.lower()}-evaluation.json"
        require(hashed(evaluation) == combined["evaluation_sha256"][package], "Package evaluation changed")
        for session in read(evaluation)["sessions"]:
            variants = {mode: next(r["windows"] for r in data["sessions"]
                                   if r["package"] == package and r["ordinal"] == session["ordinal"]) for mode, data in measured.items()}
            windows = analyze_session(session, variants, references, scope)
            runs.append({"package": package, "ordinal": session["ordinal"], "windows": windows})
            if session["condition"] == "treatment":
                for mode, sequence in windows.items():
                    first = next((w for w in sequence if w["phase"] == "intervention" and w["application_alarm"] is True), None)
                    event_results[mode].append({"package": package, "target": session["target"], "first_application_alarm": first})
    summary = {}
    for mode, events in event_results.items():
        summary[mode] = {}
        for method in (*TRACE_METHODS, "r2_score", "cpu"):
            candidates = [(e["target"], e["first_application_alarm"]["methods"][method]["candidate"] if e["first_application_alarm"] else None) for e in events]
            summary[mode][method] = {"correct": sum(target == candidate for target, candidate in candidates),
                                     "wrong": sum(candidate is not None and target != candidate for target, candidate in candidates),
                                     "abstained": sum(candidate is None for _, candidate in candidates)}
    output = DATA / "trace-source-evaluation.json"
    require(not output.exists(), "Preserve existing trace source evaluation")
    atomic_json(output, {"schema": "bank-trace-source-evaluation/1.0", "scope": "offline development",
                         "combined_sha256": hashed(combined_path), "reference_sha256": hashed(pilot_path),
                         "feature_policy_sha256": hashed(POLICY), "implementation_sha256": hashed(__file__),
                         "rule": {"min_reference_spans": REFERENCE_MIN, "min_window_spans": WINDOW_MIN, "min_ratio": MIN_RATIO,
                                  "prior_window_bonus": PRIOR_BONUS, "maximum_prior_windows": MAX_PRIOR},
                         "reference": [{"workload": list(key), "routes": [{"service": r[0], "operation": r[1], "p95_ns": list(v)}
                                                                        for r, v in sorted(routes.items())]} for key, routes in sorted(references.items())],
                         "summary": summary, "events": event_results, "runs": runs})
    atomic_json(output.with_name("trace-source-evaluation-seal.json"), {"evaluation_sha256": hashed(output)})
    print(json.dumps({"output": str(output), "summary": summary, "events": {mode: [{"package": r["package"], "target": r["target"],
        "candidates": {k: v["candidate"] for k, v in r["first_application_alarm"]["methods"].items()} if r["first_application_alarm"] else None}
        for r in rows] for mode, rows in event_results.items()}}))


if __name__ == "__main__":
    main()
