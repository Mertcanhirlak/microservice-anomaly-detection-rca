"""Prepare/verify preregistration only; this command never starts an experiment."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.fault_plan import DEFAULT_SPEC, create_plan, verify_plan
from experiments.protocol import atomic_json

parser = argparse.ArgumentParser(description=__doc__)
commands = parser.add_subparsers(dest="command", required=True)
plan = commands.add_parser("plan")
plan.add_argument("--spec", type=Path, default=DEFAULT_SPEC)
plan.add_argument("--bundle", type=Path, required=True)
verify = commands.add_parser("verify")
verify.add_argument("--study", type=Path, required=True)
for sub in (plan, verify):
    sub.add_argument("--report", type=Path, help="New output path for planning-only verification evidence")
args = parser.parse_args()
if args.report and args.report.exists():
    parser.error("Preserve existing evidence; choose a new report path")
study = create_plan(args.spec, args.bundle) if args.command == "plan" else args.study
result = verify_plan(study)
if args.report:
    atomic_json(args.report, result)
print(json.dumps(result))
