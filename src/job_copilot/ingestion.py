"""Fetch public Greenhouse and Lever listings into the local job database."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, ValidationError

from job_copilot.config import Settings, load_settings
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


class AshbySource(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    company_name: str = Field(
        min_length=1,
        validation_alias=AliasChoices("company_name", "company"),
    )
    board_name: str = Field(
        min_length=1,
        validation_alias=AliasChoices("board_name", "board", "site"),
    )


class JobSourcesConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    greenhouse: list[GreenhouseSource] = Field(default_factory=list)
    lever: list[LeverSource] = Field(default_factory=list)
    ashby: list[AshbySource] = Field(default_factory=list)
    remotive: bool = False
    arbeitnow: bool = False
    adzuna: bool = False
    adzuna_query: str = "software engineer"
    adzuna_location: str = "India"
    india_only: bool = False
    job_type: Literal["all", "full_time", "internship"] = "all"
    location_keywords: list[str] = Field(default_factory=list)


DEFAULT_INDIA_LOCATION_KEYWORDS = (
    "India",
    "Bengaluru",
    "Bangalore",
    "Hyderabad",
    "Pune",
    "Mumbai",
    "Gurugram",
    "Gurgaon",
    "Noida",
    "Chennai",
    "Delhi",
    "Remote",
)


_INTERNSHIP_TITLE_RE = re.compile(
    r"\b(intern|internship|internships|trainee|apprentice)\b",
    flags=re.IGNORECASE,
)


def is_internship_title(title: str) -> bool:
    """Return True when a job title indicates an internship or trainee role."""

    return _INTERNSHIP_TITLE_RE.search(title) is not None


def _matches_location_keywords(location: str | None, keywords: tuple[str, ...] | list[str]) -> bool:
    if not location:
        return False
    normalized = location.casefold()
    return any(kw.strip().casefold() in normalized for kw in keywords if kw.strip())


_INDIA_LOCATION_MARKERS = (
    "india",
    "bengaluru",
    "bangalore",
    "hyderabad",
    "pune",
    "mumbai",
    "navi mumbai",
    "thane",
    "chennai",
    "delhi",
    "new delhi",
    "gurugram",
    "gurgaon",
    "noida",
    "kolkata",
    "ahmedabad",
    "kochi",
    "chandigarh",
    "jaipur",
    "indore",
)


def is_india_location(location: str | None) -> bool:
    """Return True when a job location is in India or explicitly Remote-India."""

    if not location:
        return False
    normalized = location.casefold()
    return any(marker in normalized for marker in _INDIA_LOCATION_MARKERS)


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
    _BLOCK_TAGS = {
        "article",
        "blockquote",
        "dd",
        "div",
        "dl",
        "dt",
        "figcaption",
        "figure",
        "footer",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "li",
        "main",
        "ol",
        "p",
        "section",
        "ul",
    }
    _PARAGRAPH_TAGS = {
        "blockquote",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "p",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def _line_break(self, count: int = 1) -> None:
        trailing_breaks = 0
        for part in reversed(self.parts):
            if part != "\n":
                break
            trailing_breaks += 1
        self.parts.extend("\n" for _ in range(max(0, count - trailing_breaks)))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._PARAGRAPH_TAGS:
            self._line_break(2)
        elif tag in {"br", "hr"} or tag in self._BLOCK_TAGS:
            self._line_break()
        if tag == "li":
            self.parts.append("- ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._PARAGRAPH_TAGS:
            self._line_break(2)
        elif tag in {"br", "hr"} or tag in self._BLOCK_TAGS:
            self._line_break()

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def html_to_text(value: str) -> str:
    """Convert job description markup to readable text while preserving sections."""

    parser = _HTMLTextParser()
    parser.feed(value)
    parser.close()
    lines = []
    for line in "".join(parser.parts).splitlines():
        normalized = re.sub(r"\s+", " ", line).strip()
        if normalized:
            lines.append(normalized)
        elif lines and lines[-1]:
            lines.append("")
    return "\n".join(lines).strip()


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
                description=html_to_text(content),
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
                html_to_text(html_description)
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


def fetch_ashby_jobs(
    board_name: str, company_name: str, timeout: float = 15
) -> list[JobCreate]:
    """Fetch and normalize listings from a public Ashby job board."""

    board = quote(board_name.strip(), safe="")
    if not board or not company_name.strip():
        raise ValueError("An Ashby board name and company name are required.")

    url = f"https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true"
    records = _records(_fetch_json(url, timeout), "Ashby")
    jobs = []
    for record in records:
        description = record.get("descriptionPlain")
        if not isinstance(description, str) or not description.strip():
            html_description = record.get("descriptionHtml")
            description = (
                html_to_text(html_description)
                if isinstance(html_description, str)
                else ""
            )
        if not description:
            raise JobSourceError("Ashby job is missing a usable description.")

        location = record.get("location")
        workplace = record.get("workplaceType")
        work_mode = (
            workplace.strip()
            if isinstance(workplace, str) and workplace.strip() in {"Remote", "Hybrid", "On-site"}
            else ("Remote" if record.get("isRemote") is True else None)
        )
        jobs.append(
            JobCreate(
                title=_required_text(record, "title", "Ashby"),
                company=company_name.strip(),
                url=_required_text(record, "jobUrl", "Ashby"),
                description=description.strip(),
                location=location.strip() if isinstance(location, str) and location.strip() else None,
                work_mode=work_mode,
            )
        )
    return jobs


def fetch_remotive_jobs(timeout: float = 15) -> list[JobCreate]:
    """Fetch and normalize listings from Remotive's public remote-jobs API."""

    url = "https://remotive.com/api/remote-jobs?limit=100"
    records = _records(_fetch_json(url, timeout), "Remotive")
    jobs = []
    for record in records:
        description = record.get("description")
        if not isinstance(description, str) or not description.strip():
            raise JobSourceError("Remotive job is missing a usable description.")

        location = record.get("candidate_required_location")
        salary = record.get("salary")
        jobs.append(
            JobCreate(
                title=_required_text(record, "title", "Remotive"),
                company=_required_text(record, "company_name", "Remotive"),
                url=_required_text(record, "url", "Remotive"),
                description=html_to_text(description),
                location=location.strip() if isinstance(location, str) and location.strip() else None,
                work_mode="Remote",
                salary_info=salary.strip() if isinstance(salary, str) and salary.strip() else None,
            )
        )
    return jobs


def fetch_remotive_jobs(limit: int = 100, timeout: float = 15) -> list[JobCreate]:
    """Fetch and normalize public remote job listings from Remotive."""

    url = f"https://remotive.com/api/remote-jobs?limit={max(1, limit)}"
    payload = _fetch_json(url, timeout)
    records = _records(payload, "Remotive")
    jobs: list[JobCreate] = []
    for record in records:
        description_html = record.get("description")
        description = (
            html_to_text(description_html)
            if isinstance(description_html, str)
            else ""
        )
        if not description:
            continue
        location = record.get("candidate_required_location")
        salary = record.get("salary")
        jobs.append(
            JobCreate(
                title=_required_text(record, "title", "Remotive"),
                company=_required_text(record, "company_name", "Remotive"),
                url=_required_text(record, "url", "Remotive"),
                description=description,
                location=location.strip() if isinstance(location, str) and location.strip() else "Remote",
                work_mode="Remote",
                salary_info=salary.strip() if isinstance(salary, str) and salary.strip() else None,
            )
        )
    return jobs


def fetch_arbeitnow_jobs(limit: int = 100, timeout: float = 15) -> list[JobCreate]:
    """Fetch and normalize public job listings from Arbeitnow."""

    url = "https://www.arbeitnow.com/api/job-board-api"
    payload = _fetch_json(url, timeout)
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise JobSourceError("Arbeitnow response did not contain a data list.")
    jobs: list[JobCreate] = []
    for record in payload["data"][: max(1, limit)]:
        if not isinstance(record, dict):
            continue
        description_html = record.get("description")
        description = (
            html_to_text(description_html)
            if isinstance(description_html, str)
            else ""
        )
        if not description:
            continue
        location = record.get("location")
        work_mode = "Remote" if record.get("remote") is True else None
        jobs.append(
            JobCreate(
                title=_required_text(record, "title", "Arbeitnow"),
                company=_required_text(record, "company_name", "Arbeitnow"),
                url=_required_text(record, "url", "Arbeitnow"),
                description=description,
                location=location.strip() if isinstance(location, str) and location.strip() else None,
                work_mode=work_mode,
            )
        )
    return jobs


def fetch_adzuna_india_jobs(
    app_id: str,
    app_key: str,
    *,
    what: str = "software engineer",
    where: str = "India",
    results_per_page: int = 50,
    timeout: float = 15,
) -> list[JobCreate]:
    """Fetch and normalize listings from the official Adzuna India API."""

    if not app_id.strip() or not app_key.strip():
        return []
    query = urlencode(
        {
            "app_id": app_id.strip(),
            "app_key": app_key.strip(),
            "results_per_page": str(max(1, min(results_per_page, 50))),
            "what": what.strip() or "software engineer",
            "where": where.strip() or "India",
            "content-type": "application/json",
        }
    )
    url = f"https://api.adzuna.com/v1/api/jobs/in/search/1?{query}"
    payload = _fetch_json(url, timeout)
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise JobSourceError("Adzuna response did not contain a results list.")

    jobs: list[JobCreate] = []
    for record in payload["results"]:
        if not isinstance(record, dict):
            continue
        description = record.get("description")
        if not isinstance(description, str) or not description.strip():
            continue
        company_obj = record.get("company")
        company_name = (
            company_obj.get("display_name")
            if isinstance(company_obj, dict)
            else None
        )
        loc_obj = record.get("location")
        location_name = (
            loc_obj.get("display_name")
            if isinstance(loc_obj, dict)
            else None
        )
        sal_min = record.get("salary_min")
        sal_max = record.get("salary_max")
        salary_info: str | None = None
        if isinstance(sal_min, (int, float)) or isinstance(sal_max, (int, float)):
            bounds = "-".join(
                str(round(v))
                for v in (sal_min, sal_max)
                if isinstance(v, (int, float))
            )
            if bounds:
                salary_info = f"INR {bounds} per year"
        jobs.append(
            JobCreate(
                title=_required_text(record, "title", "Adzuna"),
                company=(
                    company_name.strip()
                    if isinstance(company_name, str) and company_name.strip()
                    else "Company listed on Adzuna"
                ),
                url=_required_text(record, "redirect_url", "Adzuna"),
                description=html_to_text(description),
                location=(
                    location_name.strip()
                    if isinstance(location_name, str) and location_name.strip()
                    else None
                ),
                salary_info=salary_info,
            )
        )
    return jobs


def fetch_from_sources(
    sources: JobSourcesConfig,
    timeout: float = 15,
) -> tuple[list[JobCreate], list[str]]:
    """Fetch listings from all configured boards concurrently, isolating per-board errors."""

    tasks: list[tuple[str, Any]] = []

    for gh in sources.greenhouse:
        tasks.append(
            (
                f"Greenhouse ({gh.company_name} / {gh.board_token})",
                lambda g=gh: fetch_greenhouse_jobs(g.board_token, g.company_name, timeout=timeout),
            )
        )
    for lever in sources.lever:
        tasks.append(
            (
                f"Lever ({lever.company_name} / {lever.site})",
                lambda lv=lever: fetch_lever_jobs(lv.site, lv.company_name, timeout=timeout),
            )
        )
    for ashby in sources.ashby:
        tasks.append(
            (
                f"Ashby ({ashby.company_name} / {ashby.board_name})",
                lambda ab=ashby: fetch_ashby_jobs(ab.board_name, ab.company_name, timeout=timeout),
            )
        )
    if sources.remotive:
        tasks.append(("Remotive", lambda: fetch_remotive_jobs(timeout=timeout)))
    if sources.arbeitnow:
        tasks.append(("Arbeitnow", lambda: fetch_arbeitnow_jobs(timeout=timeout)))
    if sources.adzuna:
        app_id = os.getenv("ADZUNA_APP_ID", "").strip()
        app_key = os.getenv("ADZUNA_APP_KEY", "").strip()
        if app_id and app_key:
            tasks.append(
                (
                    "Adzuna India",
                    lambda aid=app_id, akey=app_key: fetch_adzuna_india_jobs(
                        aid,
                        akey,
                        what=sources.adzuna_query,
                        where=sources.adzuna_location,
                        timeout=timeout,
                    ),
                )
            )

    all_jobs: list[JobCreate] = []
    board_errors: list[str] = []

    if tasks:
        with ThreadPoolExecutor(max_workers=min(6, len(tasks))) as executor:
            future_to_label = {
                executor.submit(fn): label for label, fn in tasks
            }
            for future in as_completed(future_to_label):
                label = future_to_label[future]
                try:
                    all_jobs.extend(future.result())
                except (JobSourceError, ValidationError, ValueError) as error:
                    board_errors.append(f"{label}: {error}")

    if sources.location_keywords:
        all_jobs = [
            job
            for job in all_jobs
            if _matches_location_keywords(job.location, sources.location_keywords)
        ]
    elif sources.india_only:
        all_jobs = [job for job in all_jobs if is_india_location(job.location)]

    if sources.job_type == "internship":
        all_jobs = [job for job in all_jobs if is_internship_title(job.job_title)]
    elif sources.job_type == "full_time":
        all_jobs = [job for job in all_jobs if not is_internship_title(job.job_title)]

    return all_jobs, board_errors


def _is_ollama_reachable(settings: Settings) -> bool:
    import httpx

    try:
        response = httpx.get(f"{settings.ollama_base_url}/models", timeout=1.5)
        return response.status_code < 500
    except httpx.HTTPError:
        return False


def fetch_and_score_sources(
    sources_path: Path,
    profile: Profile | None,
    repository: JobRepository,
    *,
    timeout: float = 15,
    minimum_score: int | None = None,
    settings: Settings | None = None,
    check_ollama: bool = False,
) -> FetchAndScoreResult:
    """Fetch configured boards, store new DISCOVERED jobs, and score them via Ollama."""

    sources = load_sources(sources_path)
    fetched_jobs, board_errors = fetch_from_sources(sources, timeout=timeout)
    ingestion_result = ingest_jobs(fetched_jobs, repository)

    if profile is None:
        return FetchAndScoreResult(
            fetched=ingestion_result.discovered,
            added=ingestion_result.added,
            duplicates=ingestion_result.skipped_duplicates,
            queued=0,
            rejected=0,
            board_errors=board_errors,
            scoring_errors=[
                "Skipped scoring: profile.json not found. Saved listings as DISCOVERED."
            ],
        )

    active_settings = settings or load_settings()
    if check_ollama and not _is_ollama_reachable(active_settings):
        return FetchAndScoreResult(
            fetched=ingestion_result.discovered,
            added=ingestion_result.added,
            duplicates=ingestion_result.skipped_duplicates,
            queued=0,
            rejected=0,
            board_errors=board_errors,
            scoring_errors=[
                f"Skipped scoring: local Ollama is offline at {active_settings.ollama_base_url}. "
                "Saved listings as DISCOVERED."
            ],
        )

    scored_results, scoring_errors = score_discovered_jobs(
        profile,
        repository,
        minimum_score=minimum_score,
        settings=active_settings,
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


_TRACKING_QUERY_PARAMS = frozenset({"gh_src", "ref", "source"})


def _canonical_job_url(raw_url: str) -> str:
    parsed = urlsplit(raw_url)
    kept_params = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if not k.casefold().startswith("utm_") and k.casefold() not in _TRACKING_QUERY_PARAMS
    ]
    return urlunsplit(
        (
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            urlencode(kept_params),
            "",
        )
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
        canonical = _canonical_job_url(url)
        if (
            canonical in seen_urls
            or repository.contains_url(url)
            or (canonical != url and repository.contains_url(canonical))
        ):
            skipped += 1
            continue
        job_to_save = (
            job if canonical == url else job.model_copy(update={"job_url": canonical})
        )
        repository.add(job_to_save)
        seen_urls.add(canonical)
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

    ashby = subparsers.add_parser("ashby", help="Import an Ashby job board.")
    ashby.add_argument("--board-name", required=True)

    remotive = subparsers.add_parser(
        "remotive",
        help="Import public remote listings from Remotive (maximum 4 fetches per day advised).",
    )
    remotive.add_argument("--database", default="jobs.sqlite3")
    remotive.add_argument("--timeout", type=float, default=15)

    for subparser in (greenhouse, lever, ashby):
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
        elif args.source == "lever":
            jobs = fetch_lever_jobs(args.site, args.company, args.timeout)
        elif args.source == "ashby":
            jobs = fetch_ashby_jobs(args.board_name, args.company, args.timeout)
        else:
            jobs = fetch_remotive_jobs(args.timeout)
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
