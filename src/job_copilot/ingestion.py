"""Fetch public Greenhouse and Lever listings into the local job database."""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, ValidationError

from job_copilot.config import Settings
from job_copilot.jobs import JobCreate, JobRepository, JobStatus
from job_copilot.matcher import score_discovered_jobs
from job_copilot.profile import Profile


class JobSourceError(Exception):
    """Raised when a public job source cannot provide usable listings."""


@dataclass(frozen=True)
class IngestionResult:
    discovered: int
    added: int
    skipped_duplicates: int


@dataclass(frozen=True)
class FetchAndScoreResult:
    fetched: int
    added: int
    duplicates: int
    queued: int
    rejected: int
    board_errors: list[str] = field(default_factory=list)
    scoring_errors: list[str] = field(default_factory=list)


class GreenhouseSource(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    company_name: str = Field(
        min_length=1,
        validation_alias=AliasChoices("company_name", "company"),
    )
    board_token: str = Field(
        min_length=1,
        validation_alias=AliasChoices("board_token", "token"),
    )


class LeverSource(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    company_name: str = Field(
        min_length=1,
        validation_alias=AliasChoices("company_name", "company"),
    )
    site: str = Field(
        min_length=1,
        validation_alias=AliasChoices("site", "company_handle", "handle"),
    )


class JobSourcesConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    greenhouse: list[GreenhouseSource] = Field(default_factory=list)
    lever: list[LeverSource] = Field(default_factory=list)


def load_sources(path: Path) -> JobSourcesConfig:
    """Load and validate configured Greenhouse and Lever job sources."""

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise FileNotFoundError(
            f"Sources file was not found: {path}. Copy sources.example.json to sources.json first."
        ) from error
    except json.JSONDecodeError as error:
        raise ValueError(f"Sources file is not valid JSON: {path}") from error

    return JobSourcesConfig.model_validate(data)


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


def _greenhouse_salary(record: dict[str, Any]) -> str | None:
    ranges = record.get("pay_input_ranges")
    if not isinstance(ranges, list):
        return None
    for entry in ranges:
        if not isinstance(entry, dict):
            continue
        currency = str(entry.get("currency_type") or "").strip()
        min_cents = entry.get("min_cents")
        max_cents = entry.get("max_cents")
        if isinstance(min_cents, (int, float)) or isinstance(max_cents, (int, float)):
            low = round(min_cents / 100) if isinstance(min_cents, (int, float)) else None
            high = round(max_cents / 100) if isinstance(max_cents, (int, float)) else None
            bounds = "-".join(str(v) for v in (low, high) if v is not None)
            if bounds:
                return f"{currency} {bounds} per year".strip()
    return None


def _lever_salary(record: dict[str, Any]) -> str | None:
    salary_range = record.get("salaryRange")
    if not isinstance(salary_range, dict):
        return None
    low = salary_range.get("min")
    high = salary_range.get("max")
    if not isinstance(low, (int, float)) and not isinstance(high, (int, float)):
        return None
    currency = str(salary_range.get("currency") or "").strip()
    interval = str(salary_range.get("interval") or "").strip()
    bounds = "-".join(str(round(v)) for v in (low, high) if isinstance(v, (int, float)))
    if not bounds:
        return None
    parts = [part for part in (currency, bounds, interval) if part]
    return " ".join(parts)


def _lever_work_mode(record: dict[str, Any]) -> str | None:
    workplace = record.get("workplaceType")
    if not isinstance(workplace, str):
        return None
    normalized = workplace.strip().casefold()
    if normalized == "remote":
        return "Remote"
    if normalized == "hybrid":
        return "Hybrid"
    if normalized in {"onsite", "on-site"}:
        return "On-site"
    return None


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
                location=location_name.strip() if isinstance(location_name, str) and location_name.strip() else None,
                salary_info=_greenhouse_salary(record),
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
                location=location.strip() if isinstance(location, str) and location.strip() else None,
                work_mode=_lever_work_mode(record),
                salary_info=_lever_salary(record),
            )
        )
    return jobs


def fetch_from_sources(
    sources: JobSourcesConfig,
    timeout: float = 15,
) -> tuple[list[JobCreate], list[str]]:
    """Fetch listings from all configured boards, isolating per-board errors."""

    all_jobs: list[JobCreate] = []
    board_errors: list[str] = []

    for gh in sources.greenhouse:
        try:
            all_jobs.extend(
                fetch_greenhouse_jobs(gh.board_token, gh.company_name, timeout=timeout)
            )
        except (JobSourceError, ValidationError, ValueError) as error:
            board_errors.append(
                f"Greenhouse ({gh.company_name} / {gh.board_token}): {error}"
            )

    for lever in sources.lever:
        try:
            all_jobs.extend(
                fetch_lever_jobs(lever.site, lever.company_name, timeout=timeout)
            )
        except (JobSourceError, ValidationError, ValueError) as error:
            board_errors.append(
                f"Lever ({lever.company_name} / {lever.site}): {error}"
            )

    return all_jobs, board_errors


def fetch_and_score_sources(
    sources_path: Path,
    profile: Profile,
    repository: JobRepository,
    *,
    timeout: float = 15,
    minimum_score: int | None = None,
    settings: Settings | None = None,
) -> FetchAndScoreResult:
    """Fetch configured boards, store new DISCOVERED jobs, and score them via Ollama."""

    sources = load_sources(sources_path)
    fetched_jobs, board_errors = fetch_from_sources(sources, timeout=timeout)
    ingestion_result = ingest_jobs(fetched_jobs, repository)

    scored_results, scoring_errors = score_discovered_jobs(
        profile,
        repository,
        minimum_score=minimum_score,
        settings=settings,
    )
    queued = sum(1 for job, _ in scored_results if job.status == JobStatus.QUEUED)
    rejected = sum(1 for job, _ in scored_results if job.status == JobStatus.REJECTED)
    formatted_scoring_errors = [
        f"Job {job_id}: {message}" for job_id, message in scoring_errors
    ]

    return FetchAndScoreResult(
        fetched=ingestion_result.discovered,
        added=ingestion_result.added,
        duplicates=ingestion_result.skipped_duplicates,
        queued=queued,
        rejected=rejected,
        board_errors=board_errors,
        scoring_errors=formatted_scoring_errors,
    )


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
