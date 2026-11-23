import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.fault_processing import process_study

parser = argparse.ArgumentParser(description="Evaluate a complete fault batch with the unchanged frozen models")
for name in ("study", "preregistration-proof", "prepared", "features", "evaluation", "report"):
    parser.add_argument("--"+name, type=Path, required=True)
args = parser.parse_args()
result = process_study(args.study, args.preregistration_proof, args.prepared, args.features, args.evaluation, args.report)
print(json.dumps({name: result[name] for name in ("passed", "measured_requests", "generator_drops", "evaluation", "summaries")}))
raise SystemExit(0 if result["passed"] else 2)
