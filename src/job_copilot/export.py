"""Export locally stored job history as CSV or JSON."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from job_copilot.jobs import Job, JobRepository, JobStatus


def job_export_row(job: Job) -> dict[str, object]:
    """Create a privacy-conscious, flat representation of a stored job."""

    return {
        "id": job.id,
        "title": job.title,
        "company": job.company,
        "url": str(job.url),
        "location": job.location,
        "work_mode": job.work_mode,
        "fit_score": job.fit_score,
        "missing_skills": ", ".join(job.missing_skills),
        "status": job.status.value,
    }


def export_jobs(
    repository: JobRepository,
    output_path: str | Path,
    *,
    status: JobStatus | None = None,
    format: str = "csv",
) -> int:
    """Export filtered jobs and return the number exported."""

    if format not in {"csv", "json"}:
        raise ValueError("Export format must be 'csv' or 'json'.")

    jobs = repository.list(status)
    rows = [job_export_row(job) for job in jobs]
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    if format == "csv":
        fieldnames = [
            "id",
            "title",
            "company",
            "url",
            "location",
            "work_mode",
            "fit_score",
            "missing_skills",
            "status",
        ]
        with path.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
    else:
        path.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    return len(rows)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Export locally stored jobs and application pipeline status."
    )
    parser.add_argument("--database", default="jobs.sqlite3")
    parser.add_argument("--output", required=True)
    parser.add_argument(
        "--format",
        choices=("csv", "json"),
        default=None,
        help="Defaults to the output filename extension.",
    )
    parser.add_argument(
        "--status",
        choices=[status.value for status in JobStatus],
        default=None,
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        format_name = args.format
        if format_name is None:
            suffix = Path(args.output).suffix.casefold()
            format_name = "json" if suffix == ".json" else "csv"

        status = JobStatus(args.status) if args.status else None
        count = export_jobs(
            JobRepository(args.database),
            args.output,
            status=status,
            format=format_name,
        )
    except (OSError, ValueError, ValidationError, SQLAlchemyError) as error:
        print(f"Job export failed: {error}", file=sys.stderr)
        return 1

    print(f"Exported {count} jobs to {args.output}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
