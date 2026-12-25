"""The command that starts the app."""

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="roleradar", description="Finds jobs for you and tracks your applications.")
    commands = parser.add_subparsers(dest="command", required=True)
    server = commands.add_parser("serve", help="open the app on this computer")
    server.add_argument("--port", type=int, default=8000)
    return serve(parser.parse_args(argv).port)


def serve(port: int) -> int:
    """Start the web app on this computer only."""
    import uvicorn

    print(f"RoleRadar is at http://localhost:{port}  (press Ctrl+C to stop)")
    uvicorn.run("roleradar.api:create_app", factory=True, host="127.0.0.1", port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
