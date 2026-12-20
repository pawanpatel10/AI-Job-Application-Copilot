"""Start the localhost operations UI."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from job_copilot.config import load_settings
from job_copilot.dashboard import create_dashboard_server
from job_copilot.jobs import JobRepository
from job_copilot.profile import load_profile


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Manage local job evaluations and human-reviewed autofill."
    )
    parser.add_argument("--profile", default="profile.json")
    parser.add_argument("--database")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        settings = load_settings()
        load_profile(Path(args.profile))
        repository = JobRepository(args.database or settings.database_path)
        server = create_dashboard_server(
            repository,
            Path(args.profile),
            args.host,
            args.port,
        )
    except (OSError, ValueError, ValidationError, SQLAlchemyError) as error:
        print(f"Application UI could not start: {error}", file=sys.stderr)
        return 1

    host, port = server.server_address[:2]
    print(f"Job Copilot running at http://{host}:{port}/ (press Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nJob Copilot stopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
