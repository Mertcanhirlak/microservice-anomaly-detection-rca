import argparse
import json
import sys
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description="Prepare common telemetry without training or filling data")
parser.add_argument("--output", type=Path, required=True)
parser.add_argument("--research", type=Path, default=repo.parent / "research")
parser.add_argument("--dependency-path", type=Path, default=repo.parent / "tmp/research_runtime")
parser.add_argument("--verify", action="store_true", help="Verify an existing output instead of converting")
args = parser.parse_args()
sys.path.insert(0, str(repo))
if args.dependency_path.is_dir():
    sys.path.insert(0, str(args.dependency_path))
from experiments.protocol import LOCK
if LOCK.exists():
    raise SystemExit("Offline conversion refused during an active measurement")
from ml_data.prepare import build, verify_prepared
if args.verify:
    print(json.dumps(verify_prepared(args.output)))
else:
    result = build(args.output, args.research)
    print(json.dumps({"status": result["status"], "sessions": len(result["sessions"]), "rows": result["rows"]}))
