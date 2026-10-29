import argparse
import json
import sys
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repo.parent / "tmp/research_runtime"))
sys.path.insert(0, str(repo))
from experiments.protocol import LOCK
from ml_data.features import build_features, verify_features

parser = argparse.ArgumentParser()
parser.add_argument("--prepared", type=Path, default=Path("datasets/prepared/20261028-v3"))
parser.add_argument("--output", type=Path, required=True)
parser.add_argument("--verify", action="store_true")
args = parser.parse_args()
if LOCK.exists():
    raise SystemExit("Feature work is refused while an experiment is active")
if args.verify:
    print(json.dumps(verify_features(args.output)))
else:
    result = build_features(args.prepared, args.output)
    print(json.dumps({"status": result["status"], "rows": result["rows"]}))
