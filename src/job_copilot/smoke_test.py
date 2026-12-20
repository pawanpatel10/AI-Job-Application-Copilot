"""Run a real local-model scoring pass against a temporary SQLite database."""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit, urlunsplit

import httpx
from pydantic import ValidationError
from pydantic_ai.exceptions import ModelHTTPError, UnexpectedModelBehavior
from sqlalchemy.exc import SQLAlchemyError

from job_copilot.config import Settings, load_settings, validate_ollama_url
from job_copilot.jobs import Job, JobCreate, JobRepository, JobStatus
from job_copilot.matcher import FitEvaluation, score_one_job
from job_copilot.profile import extract_resume_text, load_profile


@dataclass(frozen=True)
class SmokeTestResult:
    job_title: str
    fit_score: int
    status: JobStatus
    matching_skills: tuple[str, ...]
    missing_skills: tuple[str, ...]
    resume_characters: int


def _ollama_tags_url(base_url: str) -> str:
    parsed = urlsplit(base_url)
    path = parsed.path.rstrip("/")
    if path.endswith("/v1"):
        path = path[:-3]
    return urlunsplit(
        (parsed.scheme, parsed.netloc, f"{path}/api/tags", "", "")
    )


def check_local_ollama(settings: Settings) -> None:
    """Verify the configured local Ollama endpoint and requested model exist."""

    validate_ollama_url(settings.ollama_base_url)
    endpoint = _ollama_tags_url(settings.ollama_base_url)
    try:
        response = httpx.get(endpoint, timeout=5)
        response.raise_for_status()
        payload = response.json()
    except httpx.HTTPError as error:
        raise RuntimeError(
            f"Could not reach local Ollama at {endpoint}: {error}"
        ) from error
    except ValueError as error:
        raise RuntimeError(
            f"Local Ollama returned invalid JSON from {endpoint}."
        ) from error

    models = payload.get("models") if isinstance(payload, dict) else None
    if not isinstance(models, list):
        raise RuntimeError("Local Ollama response did not contain a models list.")

    requested = settings.ollama_model
    installed = {
        model["name"]
        for model in models
        if isinstance(model, dict) and isinstance(model.get("name"), str)
    }
    has_requested_tag = ":" in requested
    model_installed = requested in installed or (
        not has_requested_tag
        and any(name.split(":", maxsplit=1)[0] == requested for name in installed)
    )
    if not model_installed:
        raise RuntimeError(
            f"Model '{settings.ollama_model}' is not installed locally. "
            f"Run 'ollama pull {settings.ollama_model}' and retry."
        )


def run_smoke_test(
    profile_path: str | Path,
    *,
    settings: Settings | None = None,
    description: str | None = None,
    minimum_score: int | None = None,
) -> SmokeTestResult:
    """Score one synthetic posting without touching the configured job database."""

    active_settings = settings or load_settings()
    validate_ollama_url(active_settings.ollama_base_url)
    profile = load_profile(Path(profile_path))
    resume_text = (
        extract_resume_text(profile.resume_pdf_path)
        if profile.resume_pdf_path is not None
        else ""
    )
    check_local_ollama(active_settings)

    job_description = (
        description
        if description is not None
        else "Synthetic smoke-test posting. Required experience includes "
        + ", ".join(profile.skills[:5])
        + "."
    )
    if not job_description.strip():
        raise ValueError("The smoke-test job description must not be empty.")

    job_title = profile.target_roles[0]
    salary_info = (
        f"${profile.minimum_salary:,} per year"
        if profile.minimum_salary is not None
        else None
    )
    with TemporaryDirectory(prefix="job-copilot-smoke-") as directory:
        repository = JobRepository(Path(directory) / "smoke.sqlite3")
        try:
            job = repository.add(
                JobCreate(
                    job_url="https://smoke.invalid/sample-role",
                    company_name="Smoke Test",
                    job_title=job_title,
                    job_description=job_description,
                    location=(
                        profile.preferred_locations[0]
                        if profile.preferred_locations
                        else profile.location
                    ),
                    work_mode=profile.work_modes[0],
                    salary_info=salary_info,
                )
            )
            saved_job, evaluation = score_one_job(
                profile,
                repository,
                job.id,
                minimum_score=minimum_score,
                resume_text=resume_text,
                settings=active_settings,
            )
            persisted_job = repository.get(job.id)
            if persisted_job is None or persisted_job.status != saved_job.status:
                raise RuntimeError(
                    "Smoke-test status was not persisted to the temporary database."
                )
            if persisted_job.status not in {JobStatus.QUEUED, JobStatus.REJECTED}:
                raise RuntimeError(
                    f"Unexpected smoke-test status: {persisted_job.status.value}."
                )
            return _result(
                saved_job,
                evaluation,
                resume_characters=len(resume_text),
            )
        finally:
            repository.engine.dispose()


def _result(
    job: Job,
    evaluation: FitEvaluation,
    *,
    resume_characters: int,
) -> SmokeTestResult:
    return SmokeTestResult(
        job_title=job.job_title,
        fit_score=evaluation.fit_score,
        status=job.status,
        matching_skills=tuple(evaluation.matching_skills),
        missing_skills=tuple(evaluation.missing_skills),
        resume_characters=resume_characters,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Check local Ollama and score a synthetic job in a temporary database."
        )
    )
    parser.add_argument("--profile", default="profile.json")
    parser.add_argument("--minimum-score", type=int)
    parser.add_argument(
        "--description",
        help="Optional sample job description; never fetches a network URL.",
    )
    args = parser.parse_args(argv)

    try:
        result = run_smoke_test(
            args.profile,
            description=args.description,
            minimum_score=args.minimum_score,
        )
    except (
        FileNotFoundError,
        ModelHTTPError,
        OSError,
        SQLAlchemyError,
        UnexpectedModelBehavior,
        ValidationError,
        ValueError,
        RuntimeError,
        httpx.HTTPError,
    ) as error:
        print(f"Smoke test failed: {error}", file=sys.stderr)
        return 1

    print("Local Ollama check: passed.")
    print(f"Profile/resume text loaded: {result.resume_characters} resume characters.")
    print(
        f"Temporary SQLite evaluation: {result.fit_score}/100, "
        f"{result.status.value}."
    )
    print(f"Matching skills: {', '.join(result.matching_skills) or 'none'}")
    print(f"Missing skills: {', '.join(result.missing_skills) or 'none'}")
    print("Temporary database removed; the configured jobs database was not changed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
