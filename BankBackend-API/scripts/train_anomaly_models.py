import argparse
import json
import sys
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repo))
from ml_models.study import fit_study, guard, verify_study
from ml_models.evaluation import evaluate_study, verify_evaluation

parser = argparse.ArgumentParser(description="Offline Bank prototype; fit/calibration and test are separate commands")
commands = parser.add_subparsers(dest="command", required=True)
fit = commands.add_parser("fit")
fit.add_argument("--features", type=Path, default=Path("datasets/features/20261028-v2"))
fit.add_argument("--output", type=Path, required=True)
evaluate = commands.add_parser("evaluate")
evaluate.add_argument("--bundle", type=Path, required=True)
evaluate.add_argument("--output", type=Path, required=True)
evaluate.add_argument("--test-features", type=Path, help="Separate forward-only Bank test feature artifact")
verify = commands.add_parser("verify")
verify.add_argument("--bundle", type=Path, required=True)
verify.add_argument("--evaluation", type=Path)
args = parser.parse_args()
guard()
if args.command == "fit":
    result = fit_study(args.features, args.output)
    print(json.dumps({"status": result["status"], **verify_study(args.output)}))
elif args.command == "evaluate":
    result = evaluate_study(args.bundle, args.output, args.test_features)
    print(json.dumps({"status": result["status"], **verify_evaluation(args.output)}))
else:
    print(json.dumps({"model": verify_study(args.bundle),
        "evaluation": verify_evaluation(args.evaluation) if args.evaluation else None}))
