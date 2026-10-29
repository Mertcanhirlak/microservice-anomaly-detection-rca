"""Entry point: plan, run, validate (offline), recover (only a dead owner)."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.engine import Runner, recover, validate
from experiments.protocol import build_plan, digest, load_config

parser = argparse.ArgumentParser()
commands = parser.add_subparsers(dest="command", required=True)
for name in ("plan", "run"):
    sub = commands.add_parser(name)
    sub.add_argument("--config", required=True, type=Path)
    if name == "run":
        sub.add_argument("--abort-after-seconds", type=float)
for name in ("validate", "recover"):
    sub = commands.add_parser(name)
    sub.add_argument("--run", required=True, type=Path)
args = parser.parse_args()
try:
    if args.command == "plan":
        config = load_config(args.config)
        plan = build_plan(config)
        print(json.dumps({"plan_sha256": digest(plan), "requests": len(plan), "config": config}, indent=2))
    elif args.command == "validate":
        result = validate(args.run)
        print(json.dumps(result))
        raise SystemExit(0 if result["integrity_passed"] and result["quality_passed"] else 2)
    else:
        run, result = Runner(args.config, args.abort_after_seconds).run_session() if args.command == "run" else recover(args.run)
        print(json.dumps({"run_path": str(run), "quality_passed": result["passed"], "errors": result["errors"]}))
        raise SystemExit(0 if result["passed"] else 2)
except Exception as error:
    print(json.dumps({"error": str(error)}), file=sys.stderr)
    raise SystemExit(1)
