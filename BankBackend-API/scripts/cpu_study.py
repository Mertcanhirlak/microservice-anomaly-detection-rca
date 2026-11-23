import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments import cpu_study as cpu
from experiments.cpu_quota import COMPOSE
from experiments.power import keep_awake


def main():
    parser = argparse.ArgumentParser(description="Matched CPU quota development package")
    sub = parser.add_subparsers(dest="action", required=True)
    starts = {"start", "counter-pilot", "nominal-pilot", "healthy-quota", "capacity-check", "stable-faults", "dose-check", "confirm-dose"}
    for name in ("start", "counter-pilot", "nominal-pilot", "healthy-quota", "capacity-check", "stable-faults", "dose-check", "confirm-dose", "check", "plan", "continuation", "resume", "status", "stop", "verify", "recover", "finish"):
        p = sub.add_parser(name)
        if name not in starts | {"check", "plan"}:
            p.add_argument("--study", type=Path, required=True)
        if name in (starts - {"healthy-quota", "capacity-check", "stable-faults", "dose-check", "confirm-dose"}) | {"plan"}:
            p.add_argument("--check-study", type=Path, action="append", required=True)
        if name in {"stable-faults", "dose-check"}:
            p.add_argument("--baseline-study", type=Path, required=True)
            p.add_argument("--warmup-seconds", type=int, choices=(72, 102), default=102)
        if name == "confirm-dose":
            p.add_argument("--dose-study", type=Path, required=True)
        if name == "healthy-quota":
            p.add_argument("--day", type=int, choices=(1, 2), required=True)
            p.add_argument("--calibration-study", type=Path)
        if name == "check":
            p.add_argument("--target", choices=("bank-account", "bank-transfer"))
        if name in starts | {"check", "resume"}:
            p.add_argument("--max-minutes", type=int)
    args = parser.parse_args()
    if args.action == "plan":
        result = cpu.create(check_paths=args.check_study)
    elif args.action == "continuation":
        result = cpu.create_continuation(args.study)
    elif args.action in {"status", "stop", "verify"}:
        result = getattr(cpu, args.action)(args.study)
    else:
        with keep_awake():
            if args.action == "recover":
                result = cpu.recover(args.study)
            elif args.action == "finish":
                result = finish(args.study)
            else:
                cpu.require(not cpu.LOCK.exists() and not cpu.BATCH_LOCK.exists(), "An experiment owns the stack")
                if args.action == "resume":
                    path = args.study
                    cpu.require(cpu.status(path)["status"] == "paused", "Only a clean paused CPU package can resume")
                else:
                    path = Path(cpu.create(check=args.action == "check", check_paths=getattr(args, "check_study", ()),
                        check_target=getattr(args, "target", None), observe_counters=args.action == "counter-pilot",
                        nominal_pilot=args.action == "nominal-pilot", healthy_day=getattr(args, "day", None),
                        calibration_path=getattr(args, "calibration_study", None), capacity=args.action == "capacity-check",
                        baseline_path=getattr(args, "baseline_study", None),
                        baseline_warmup=getattr(args, "warmup_seconds", None), dose_check=args.action == "dose-check",
                        confirmation_path=getattr(args, "dose_study", None))["study"])
                print(f"Paket: {path}", flush=True)
                cpu.command(*COMPOSE, "start")
                result = cpu.run(path, args.max_minutes)
                if result["status"] == "completed" and not result["check_only"]:
                    result.update(finish(path))
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    if result.get("status") == "completed":
        print("On kosu tamamlandi." if result["check_only"] else "Hazir. Toplama ve model degerlendirmesi tamamlandi.", flush=True)


def finish(path):
    from experiments import cpu_counter_pilot
    from ml_models.cpu_study_evaluation import evaluate
    path = cpu.plan_path(path)
    capacity_report = None
    if cpu.read(path / "design.json").get("capacity_check"):
        cpu.require(cpu.verify(path)["status"] == "completed", "Capacity screen still has unfinished attempts")
        sessions = cpu.read(path / "collection.json")["sessions"]
        capacity_report = path / "capacity-report.json"
        cpu.atomic_json(capacity_report, cpu.capacity_check.summarize(sessions))
        if not any(r["passed"] for r in sessions):
            return {"capacity_report": str(capacity_report), "accepted": 0, "capacity_status": "no_qualifying_baseline"}
    result = {**cpu.prepare(path), **evaluate(path)}
    if capacity_report is not None:
        result["capacity_report"] = str(capacity_report)
    if cpu.read(path / "design.json").get("dose_check"):
        sessions = cpu.read(path / "collection.json")["sessions"]
        report_path = path / "dose-report.json"
        cpu.atomic_json(report_path, cpu.capacity_check.dose_report(cpu.read(Path(result["metrics"])), sessions))
        result["dose_report"] = str(report_path)
    if cpu.read(path / "design.json").get("counter_pilot"):
        sessions = cpu.read(path / "collection.json")["sessions"]
        accepted = [r for r in sessions if r["passed"]]
        result["counter_review"] = cpu_counter_pilot.report(path, accepted, Path(result["evaluation"]))
        excluded = [r for r in sessions if not r["passed"]]
        if excluded:
            review_path = Path(result["counter_review"])
            review = cpu.read(review_path)
            review["healthy_review"]["quarantined_sessions"] = [
                {"ordinal": r["ordinal"], "run_path": r["run_path"], "seal_sha256": r["seal_sha256"],
                 "http_status_counts": r["audit"]["all_http_status_counts"], "disposition": r["disposition"]}
                for r in excluded]
            cpu.atomic_json(review_path, review)
    return result


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt) as error:
        print(json.dumps({"error": str(error) or type(error).__name__, "next": "Preserve files and locks; use Status to inspect"}), file=sys.stderr)
        raise SystemExit(1)
