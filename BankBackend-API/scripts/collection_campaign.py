"""Local-only development telemetry collection; no model fitting or scoring."""
import argparse
import contextlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.collection_campaign import (ALL_PROFILES, BALANCED_PROFILES, campaign_path, create_campaign,
    recover_campaign, request_stop, run_campaign, status, verify_campaign, verify_plan)


class Tee:
    def __init__(self, *outputs):
        self.outputs = outputs

    def write(self, value):
        for output in self.outputs:
            output.write(value)
            output.flush()
        return len(value)

    def flush(self):
        for output in self.outputs:
            output.flush()


def main():
    parser = argparse.ArgumentParser(description="Collect development data without an AI session")
    commands = parser.add_subparsers(dest="action", required=True)
    plan = commands.add_parser("plan", help="Create an immutable plan; does not start traffic")
    plan.add_argument("--profile", choices=ALL_PROFILES, default="pilot")
    plan.add_argument("--collection-day", type=int, default=1)
    plan.add_argument("--repeats", type=int)
    plan.add_argument("--seed", type=int)
    plan.add_argument("--min-free-gib", type=int, default=10)
    plan.add_argument("--max-growth-gib", type=int, default=8)
    completion = commands.add_parser("complete-plan", help="Plan only the missing complete blocks of a sealed failed healthy day")
    completion.add_argument("--parent", type=Path, required=True)
    completion.add_argument("--min-free-gib", type=int, default=10)
    completion.add_argument("--max-growth-gib", type=int, default=8)
    completed = commands.add_parser("prepare-completed-day", help="Prepare the explicitly compatible original and completion captures")
    completed.add_argument("--completion", type=Path, required=True)
    completed.add_argument("--output", type=Path)
    for action in ("run", "status", "stop", "verify", "recover", "prepare"):
        command = commands.add_parser(action)
        command.add_argument("--campaign", type=Path, required=True, nargs="+" if action == "prepare" else None)
        if action == "prepare":
            command.add_argument("--output", type=Path)
            command.add_argument("--exclude-failed-session", type=int, action="append", default=[],
                help="Explicit technical review only: exclude a failed session ordinal; repeat if needed")
            command.add_argument("--review-reason", help="Technical reason recorded with the immutable input selection")
        if action == "run":
            command.add_argument("--max-sessions", type=int)
            command.add_argument("--max-minutes", type=int, default=240)
    args = parser.parse_args()
    if args.action == "complete-plan":
        from experiments.balanced_completion import create_completion
        path = create_completion(args.parent,args.min_free_gib,args.max_growth_gib)
        document = verify_plan(path)
        result = {"campaign_path": str(path), "expected": document["expected"], "completion_of": document["completion_of"],
            "source_compatibility": document["source_compatibility"], "diversity": document["diversity"], "traffic_started": False}
    elif args.action == "prepare-completed-day":
        from experiments.balanced_completion import process_completed_day
        from experiments.power import keep_awake
        with keep_awake():
            result = process_completed_day(args.completion,args.output)
    elif args.action == "plan":
        repeats = args.repeats if args.repeats is not None else 1 if args.profile in {"pilot", "development", "fault-development", *BALANCED_PROFILES} else 2
        version = 3 if args.profile in BALANCED_PROFILES else 2
        path = create_campaign(args.profile, repeats, args.seed, args.min_free_gib, args.max_growth_gib, recipe_version=version, collection_day=args.collection_day)
        document = verify_plan(path)
        result = {"campaign_path": str(path), "recipe_version": version, "expected": document["expected"],
            "diversity": document["diversity"], "traffic_started": False}
    elif args.action == "run":
        from experiments.power import keep_awake
        path = campaign_path(args.campaign)
        with (path / "console.log").open("a", encoding="utf-8") as log:
            with contextlib.redirect_stdout(Tee(sys.stdout, log)):
                with keep_awake() as protection:
                    print(json.dumps(protection), flush=True)
                    result = run_campaign(path, args.max_sessions, args.max_minutes, protection)
    elif args.action == "prepare":
        from experiments.campaign_processing import process_campaigns
        from experiments.power import keep_awake
        if bool(args.exclude_failed_session) != bool(args.review_reason and args.review_reason.strip()):
            parser.error("--exclude-failed-session and a non-empty --review-reason must be supplied together")
        if len(set(args.exclude_failed_session)) != len(args.exclude_failed_session):
            parser.error("Duplicate excluded session ordinal")
        exclusions = {n: args.review_reason for n in args.exclude_failed_session}
        with keep_awake():
            result = process_campaigns(args.campaign, args.output, exclusions)
    else:
        result = {"status": status, "stop": request_stop, "verify": verify_campaign,
            "recover": recover_campaign}[args.action](args.campaign)
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt) as error:
        print(json.dumps({"error": str(error) or type(error).__name__, "action_required":
            "Inspect status/console.log. Never delete locks or retry a failed campaign automatically."}), file=sys.stderr, flush=True)
        raise SystemExit(1)
