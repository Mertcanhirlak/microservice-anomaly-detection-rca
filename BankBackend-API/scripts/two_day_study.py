"""Explicit prepare/register/fit/healthy-cross-day-evaluate/verify interface."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.power import keep_awake
from ml_models import two_day_inputs as data
from ml_models import two_day_study as study


def main():
    parser = argparse.ArgumentParser(description="Registered two-day development study; never starts traffic")
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--output", type=Path, default=data.DEFAULT_INPUTS)
    p = sub.add_parser("register")
    p.add_argument("--output", type=Path, default=study.DEFAULT_REGISTRATION)
    p.add_argument("--inputs", type=Path, default=data.DEFAULT_INPUTS)
    p = sub.add_parser("fit")
    p.add_argument("--mode", choices=("joint", "cross_day"), required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--registration", type=Path, default=study.DEFAULT_REGISTRATION)
    p = sub.add_parser("evaluate")
    p.add_argument("--cross-bundle", type=Path, required=True)
    p.add_argument("--joint-bundle", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--registration", type=Path, default=study.DEFAULT_REGISTRATION)
    p = sub.add_parser("verify")
    p.add_argument("--kind", choices=("inputs", "model", "evaluation"), required=True)
    p.add_argument("--path", type=Path, required=True)
    p = sub.add_parser("recover")
    p.add_argument("--path", type=Path, required=True)
    args = parser.parse_args()
    with keep_awake():
        if args.action == "prepare":
            result = data.prepare_inputs(args.output)
        elif args.action == "register":
            result = study.register(args.output, args.inputs)
        elif args.action == "fit":
            result = study.fit(args.mode, args.output, args.registration)
        elif args.action == "evaluate":
            result = study.evaluate(args.cross_bundle, args.joint_bundle, args.output, args.registration)
        elif args.action == "recover":
            result = study.recover(args.path)
        else:
            result = {"inputs": data.verify_inputs, "model": study.verify_bundle, "evaluation": study.verify_evaluation}[args.kind](args.path)
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt) as error:
        print(json.dumps({"error": str(error) or type(error).__name__, "action_required": "Preserve partial output and locks; inspect or recover dead owner, never overwrite"}), file=sys.stderr)
        raise SystemExit(1)
