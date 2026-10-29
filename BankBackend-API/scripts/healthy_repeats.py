import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.healthy_repeats import create_study, execute_study

parser = argparse.ArgumentParser()
commands = parser.add_subparsers(dest="command", required=True)
commands.add_parser("plan")
run = commands.add_parser("run")
run.add_argument("--study", type=Path, required=True)
args = parser.parse_args()
if args.command == "plan":
    path = create_study()
    print(json.dumps({"study_path": str(path), "status": "planned"}))
else:
    result = execute_study(args.study)
    print(json.dumps({"status": result["status"], "sessions": len(result["sessions"])}))
