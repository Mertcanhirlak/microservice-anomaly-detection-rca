import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    from ml_live import validation as pilot
    from experiments.protocol import atomic_json
    parser = argparse.ArgumentParser(description="Matched live inference technical pilot")
    parser.add_argument("action", choices=("plan", "continueplan", "preflight", "run", "status", "stop", "review", "recover"))
    parser.add_argument("--study", type=Path)
    parser.add_argument("--max-minutes", type=int, default=90)
    parser.add_argument("--max-pairs", type=int, choices=range(1, 13), metavar="1..12")
    parser.add_argument("--account-cpu-repeat", action="store_true", help="Register two matched Account CPU quota pairs")
    parser.add_argument("--account-cpu-nominal", action="store_true", help="Register four longer nominal Account CPU observations")
    parser.add_argument("--account-cpu-quota-us", type=int, help="Account repeat dose in microseconds (20000..40000)")
    parser.add_argument("--port", type=int, choices=range(1024, 65536), metavar="1024..65535", default=18100)
    args = parser.parse_args()
    if args.max_pairs is not None and args.action != "run":
        parser.error("--max-pairs is only valid for run")
    if args.account_cpu_repeat and args.action != "plan":
        parser.error("--account-cpu-repeat is only valid for plan")
    if args.account_cpu_nominal and args.action != "plan":
        parser.error("--account-cpu-nominal is only valid for plan")
    if args.account_cpu_quota_us is not None and not args.account_cpu_repeat:
        parser.error("--account-cpu-quota-us requires --account-cpu-repeat")
    if args.action == "plan":
        result = pilot.new_plan(account_cpu_repeat=args.account_cpu_repeat, account_cpu_quota_us=args.account_cpu_quota_us,
                                account_cpu_nominal=args.account_cpu_nominal)
    else:
        if not args.study:
            parser.error("--study is required")
        path = pilot.confined(args.study)
        url = f"http://127.0.0.1:{args.port}"
        if args.action == "continueplan":
            result = pilot.continue_after_startup_failure(path)
        elif args.action == "preflight":
            result = pilot.preflight(path, url=url)
        elif args.action == "run":
            result = pilot.run_study(path, args.max_minutes, url=url, max_pairs=args.max_pairs)
            if result["status"] == "completed":
                result["review"] = pilot.review(path)
        elif args.action == "review":
            result = pilot.review(path)
        elif args.action == "recover":
            result = pilot.recover(path)
        elif args.action == "status":
            state = pilot.read(path / "state.json")
            result = {"study": str(path), "status": state["status"],
                      "accepted_sessions": sum(bool(r.get("audit", {}).get("passed")) for r in state["sessions"]),
                      "attempted_sessions": len(state["sessions"]),
                      "startup_check_passed": state.get("startup_check", {}).get("audit", {}).get("passed"),
                      "active_phase": state.get("active_phase"), "active_run": state.get("active_run"),
                      "pause_reason": state.get("pause_reason"), "error": state.get("error")}
        else:
            atomic_json(path / "stop-request.json", {"requested_at_utc": pilot.utc()})
            result = {"stop_requested": True, "boundary": "after the current pair; keep PowerShell and Docker open"}
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
