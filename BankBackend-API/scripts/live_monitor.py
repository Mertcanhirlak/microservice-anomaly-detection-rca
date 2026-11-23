import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description="Read-only live OTLP window adapter")
    sub = parser.add_subparsers(dest="action", required=True)
    run = sub.add_parser("run")
    run.add_argument("--url", default="http://127.0.0.1:18100")
    run.add_argument("--max-minutes", type=int, default=60)
    run.add_argument("--grace-seconds", type=int, default=15)
    run.add_argument("--instance-id")
    run.add_argument("--session-token")
    sub.add_parser("stop")
    replay = sub.add_parser("replay")
    replay.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "replay":
        from ml_live.replay import replay_raw
        print(replay_raw(args.output))
    else:
        from ml_live.monitor import run, stop
        print(stop() if args.action == "stop" else run(args.url.rstrip("/"), args.max_minutes, args.grace_seconds, args.instance_id, args.session_token))


if __name__ == "__main__":
    main()
