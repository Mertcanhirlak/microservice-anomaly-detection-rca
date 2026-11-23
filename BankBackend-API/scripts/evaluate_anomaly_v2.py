"""Score the registered development pairs without changing any candidate model."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.power import keep_awake
from ml_models.v2_evaluation import evaluate_v2, recover_evaluation, verify_evaluation_v2


def main():
    parser = argparse.ArgumentParser(description="Sealed-model V2 development comparison; not a final blind test")
    commands = parser.add_subparsers(dest="action", required=True)
    run = commands.add_parser("run")
    run.add_argument("--bundle", type=Path, required=True)
    run.add_argument("--output", type=Path, required=True)
    for action in ("verify", "recover"):
        commands.add_parser(action).add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "run":
        with keep_awake():
            result = evaluate_v2(args.bundle, args.output)
    else:
        result = {"verify": verify_evaluation_v2, "recover": recover_evaluation}[args.action](args.output)
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt) as error:
        print(json.dumps({"error": str(error) or type(error).__name__,
            "action_required": "Preserve the attempt. Do not alter frozen thresholds, overwrite output or delete a live lock."}), file=sys.stderr)
        raise SystemExit(1)
