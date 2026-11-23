"""Explicit fit/verify/recover interface; development evaluation is a later command."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.power import keep_awake
from ml_models.v2_training import DEFAULT_REGISTRATION, fit_v2, recover_v2, verify_v2


def main():
    parser = argparse.ArgumentParser(description="Fit all registered V2 development candidates using healthy train/validation only")
    commands = parser.add_subparsers(dest="action", required=True)
    fit = commands.add_parser("fit")
    fit.add_argument("--output", type=Path, required=True)
    fit.add_argument("--registration", type=Path, default=DEFAULT_REGISTRATION)
    for action in ("verify", "recover"):
        commands.add_parser(action).add_argument("--bundle", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "fit":
        with keep_awake():
            result = fit_v2(args.output, args.registration)
    else:
        result = {"verify": verify_v2, "recover": recover_v2}[args.action](args.bundle)
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt) as error:
        print(json.dumps({"error": str(error) or type(error).__name__,
            "action_required": "Preserve partial output. Never overwrite it or delete a live lock; inspect status before a new revision."}), file=sys.stderr)
        raise SystemExit(1)
