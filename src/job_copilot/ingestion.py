"""Fetch public Greenhouse and Lever listings into the local job database."""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from pydantic import ValidationError

from job_copilot.jobs import JobCreate, JobRepository


class JobSourceError(Exception):
    """Raised when a public job source cannot provide usable listings."""


@dataclass(frozen=True)
class IngestionResult:
    discovered: int
    added: int
    skipped_duplicates: int


class _HTMLTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def _html_to_text(value: str) -> str:
    parser = _HTMLTextParser()
    parser.feed(value)
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


def _fetch_json(url: str, timeout: float) -> Any:
    request = Request(
        url,
        headers={"User-Agent": "AI-Job-Application-Copilot/0.1"},
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        raise JobSourceError(
            f"Job source returned HTTP {error.code} for {url}."
        ) from error
    except (URLError, TimeoutError, OSError) as error:
        raise JobSourceError(f"Could not fetch job listings from {url}: {error}") from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise JobSourceError(f"Job source returned invalid JSON from {url}.") from error


def _records(payload: Any, source: str) -> list[dict[str, Any]]:
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise JobSourceError(f"{source} response did not contain a jobs list.")
    if not all(isinstance(item, dict) for item in payload["jobs"]):
        raise JobSourceError(f"{source} response contained an invalid job record.")
    return payload["jobs"]


def _required_text(record: dict[str, Any], key: str, source: str) -> str:
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise JobSourceError(f"{source} job is missing required field '{key}'.")
    return value.strip()


def fetch_greenhouse_jobs(
    board_token: str, company_name: str, timeout: float = 15
) -> list[JobCreate]:
    """Fetch and normalize listings from a public Greenhouse job board."""

    token = quote(board_token.strip(), safe="")
    if not token or not company_name.strip():
        raise ValueError("A Greenhouse board token and company name are required.")

    url = f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"
    records = _records(_fetch_json(url, timeout), "Greenhouse")
    jobs = []
    for record in records:
        location = record.get("location")
        location_name = location.get("name") if isinstance(location, dict) else None
        content = record.get("content")
        if not isinstance(content, str) or not content.strip():
            raise JobSourceError("Greenhouse job is missing required field 'content'.")
        jobs.append(
            JobCreate(
                title=_required_text(record, "title", "Greenhouse"),
                company=company_name.strip(),
                url=_required_text(record, "absolute_url", "Greenhouse"),
                description=_html_to_text(content),
                location=location_name.strip() if isinstance(location_name, str) else None,
            )
        )
    return jobs


def fetch_lever_jobs(
    site: str, company_name: str, timeout: float = 15
) -> list[JobCreate]:
    """Fetch and normalize listings from a public Lever postings site."""

    site_name = site.strip()
    if not site_name or not company_name.strip():
        raise ValueError("A Lever site name and company name are required.")

    url = f"https://api.lever.co/v0/postings/{quote(site_name, safe='')}?mode=json"
    payload = _fetch_json(url, timeout)
    if not isinstance(payload, list) or not all(isinstance(item, dict) for item in payload):
        raise JobSourceError("Lever response was not a list of job records.")

    jobs = []
    for record in payload:
        categories = record.get("categories")
        location = categories.get("location") if isinstance(categories, dict) else None
        description = record.get("descriptionPlain")
        if not isinstance(description, str) or not description.strip():
            html_description = record.get("description")
            description = (
                _html_to_text(html_description)
                if isinstance(html_description, str)
                else ""
            )
        if not description:
            raise JobSourceError("Lever job is missing a usable description.")

        jobs.append(
            JobCreate(
                title=_required_text(record, "text", "Lever"),
                company=company_name.strip(),
                url=_required_text(record, "hostedUrl", "Lever"),
                description=description.strip(),
                location=location.strip() if isinstance(location, str) else None,
            )
        )
    return jobs


def ingest_jobs(
    jobs: list[JobCreate], repository: JobRepository
) -> IngestionResult:
    """Save new jobs and leave existing URLs unchanged on repeat scans."""

    added = 0
    skipped = 0
    seen_urls: set[str] = set()
    for job in jobs:
        url = str(job.url)
        if url in seen_urls or repository.contains_url(url):
            skipped += 1
            continue
        repository.add(job)
        seen_urls.add(url)
        added += 1
    return IngestionResult(
        discovered=len(jobs),
        added=added,
        skipped_duplicates=skipped,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Import public job listings.")
    subparsers = parser.add_subparsers(dest="source", required=True)

    greenhouse = subparsers.add_parser("greenhouse", help="Import a Greenhouse board.")
    greenhouse.add_argument("--board-token", required=True)

    lever = subparsers.add_parser("lever", help="Import a Lever postings site.")
    lever.add_argument("--site", required=True)

    for subparser in (greenhouse, lever):
        subparser.add_argument("--company", required=True)
        subparser.add_argument("--database", default="jobs.sqlite3")
        subparser.add_argument("--timeout", type=float, default=15)

    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one explicitly selected source import from the command line."""

    args = _build_parser().parse_args(argv)
    repository = JobRepository(args.database)

    try:
        if args.source == "greenhouse":
            jobs = fetch_greenhouse_jobs(args.board_token, args.company, args.timeout)
        else:
            jobs = fetch_lever_jobs(args.site, args.company, args.timeout)
        result = ingest_jobs(jobs, repository)
    except (JobSourceError, ValidationError, ValueError) as error:
        print(f"Job ingestion failed: {error}", file=sys.stderr)
        return 1

    print(
        f"Discovered {result.discovered} jobs; added {result.added}; "
        f"skipped {result.skipped_duplicates} duplicates."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
