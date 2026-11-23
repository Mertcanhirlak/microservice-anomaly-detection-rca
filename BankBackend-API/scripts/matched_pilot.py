"""Plan/run/status/stop/verify/prepare/score/recover the new matched r2 pilot."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments import matched_pilot as pilot
from experiments.power import keep_awake


def main():
    parser = argparse.ArgumentParser(description="Matched development pilot for frozen r2 models; never a final test")
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--seed", type=int)
    p.add_argument("--followup", action="store_true")
    for name in ("run", "status", "stop", "verify", "prepare", "score", "recover"):
        p = sub.add_parser(name)
        p.add_argument("--pilot", type=Path, required=True)
        if name == "run":
            p.add_argument("--max-sessions", type=int)
            p.add_argument("--max-minutes", type=int, default=75)
            p.add_argument("--check-only", action="store_true")
        if name == "score":
            p.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "plan":
        result = {"pilot": str(pilot.create(args.seed, args.followup)), "traffic_started": False}
    elif args.action == "status":
        result = pilot.status(args.pilot)
    elif args.action == "stop":
        result = pilot.stop(args.pilot)
    elif args.action == "verify":
        result = pilot.verify_collection(args.pilot)
    else:
        with keep_awake():
            if args.action == "run":
                result = pilot.run(args.pilot, args.max_sessions, args.max_minutes, args.check_only)
            elif args.action == "prepare":
                result = pilot.prepare(args.pilot)
            elif args.action == "recover":
                result = pilot.recover_pilot(args.pilot)
            else:
                from ml_models.matched_pilot_evaluation import evaluate
                result = evaluate(args.pilot, args.output)
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt) as error:
        print(json.dumps({"error": str(error) or type(error).__name__,
            "action_required": "Preserve partial captures and locks; never force a retry or remove a live lock"}), file=sys.stderr)
        raise SystemExit(1)
