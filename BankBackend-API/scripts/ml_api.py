import argparse
from pathlib import Path
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description="Frozen development window API")
    sub = parser.add_subparsers(dest="action", required=True)
    serve = sub.add_parser("serve")
    serve.add_argument("--port", type=int, default=18100)
    serve.add_argument("--instance-id", type=uuid.UUID)
    sub.add_parser("example")
    replay = sub.add_parser("replay")
    replay.add_argument("--url", default="http://127.0.0.1:18100")
    replay.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "serve":
        if not 1024 <= args.port <= 65535:
            parser.error("Port must be 1024..65535")
        from ml_api.server import serve
        serve(args.port, str(args.instance_id) if args.instance_id else None)
    elif args.action == "example":
        from ml_api.replay import export_example
        print(export_example())
    else:
        from ml_api.replay import replay_http
        print(replay_http(args.url.rstrip("/"), args.output))


if __name__ == "__main__":
    main()
