import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.healthy_holdout import create_holdout, run_holdout

parser = argparse.ArgumentParser()
commands = parser.add_subparsers(dest="command", required=True)
plan = commands.add_parser("plan")
plan.add_argument("--reference", type=Path, required=True)
plan.add_argument("--bundle", type=Path, required=True)
run = commands.add_parser("run")
run.add_argument("--study", type=Path, required=True)
args = parser.parse_args()
if args.command == "plan":
    print(json.dumps({"study_path": str(create_holdout(args.reference, args.bundle)), "status": "planned"}))
else:
    result = run_holdout(args.study)
    print(json.dumps({"status": result["status"], "sessions": len(result["sessions"])}))
