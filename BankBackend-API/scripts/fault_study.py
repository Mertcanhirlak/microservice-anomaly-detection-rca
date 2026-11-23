import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.fault_study import preflight, recover_study, run_study, verify_collection
from experiments.protocol import atomic_json

parser = argparse.ArgumentParser(description="Execute the original fault preregistration without changing study.json")
commands = parser.add_subparsers(dest="command", required=True)
for name in ("preflight", "run", "verify", "recover"):
    sub = commands.add_parser(name)
    sub.add_argument("--study", type=Path, required=True)
    if name != "recover":
        sub.add_argument("--preregistration-proof", type=Path, required=True)
    if name in {"preflight", "run"}:
        sub.add_argument("--previous-test-features", type=Path, nargs="+", default=[Path("datasets/features/20261029-holdout-v1")])
    if name == "preflight":
        sub.add_argument("--live", action="store_true", help="Also check running images and database counts; does not start traffic")
        sub.add_argument("--report", type=Path)
args = parser.parse_args()
if args.command == "preflight":
    if args.report and args.report.exists():
        parser.error("Preserve existing evidence; use a new report path")
    result = preflight(args.study, args.preregistration_proof, args.previous_test_features, args.live)
    if args.report:
        atomic_json(args.report, result)
elif args.command == "run":
    record = run_study(args.study, args.preregistration_proof, args.previous_test_features)
    result = {"status": record["status"], "sessions": len(record["sessions"])}
elif args.command == "verify":
    result = verify_collection(args.study, args.preregistration_proof)
else:
    result = recover_study(args.study)
print(json.dumps(result))
