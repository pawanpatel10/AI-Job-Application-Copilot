"""Explainable baseline scoring of stored jobs against a profile."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from job_copilot.jobs import Job, JobRepository, JobStatus
from job_copilot.profile import Profile, load_profile


class FitResult(BaseModel):
    """Validated fit score and the evidence used to calculate it."""

    model_config = ConfigDict(extra="forbid")

    score: int = Field(ge=0, le=100)
    skill_match: float = Field(ge=0, le=1)
    title_match: float = Field(ge=0, le=1)
    matched_skills: list[str]
    missing_skills: list[str]
    meets_threshold: bool
    reasons: list[str]


def _contains_skill(text: str, skill: str) -> bool:
    """Match a skill as a phrase rather than as part of a larger word."""

    return re.search(
        rf"(?<!\w){re.escape(skill.strip())}(?!\w)",
        text,
        flags=re.IGNORECASE,
    ) is not None


def _title_coverage(job_title: str, desired_titles: list[str]) -> float:
    job_words = set(re.findall(r"\w+", job_title.casefold()))
    coverages = []
    for desired_title in desired_titles:
        target_words = set(re.findall(r"\w+", desired_title.casefold()))
        if target_words:
            coverages.append(len(job_words & target_words) / len(target_words))
    return max(coverages, default=0.0)


def score_job(
    profile: Profile,
    job: Job,
    minimum_score: int = 80,
) -> FitResult:
    """Score one job using 80% skill coverage and 20% title relevance."""

    if not 0 <= minimum_score <= 100:
        raise ValueError("Minimum score must be between 0 and 100.")

    description = f"{job.title}\n{job.description}"
    unique_skills: dict[str, str] = {}
    for skill in profile.skills:
        cleaned = skill.strip()
        if cleaned:
            unique_skills.setdefault(cleaned.casefold(), cleaned)
    if not unique_skills:
        raise ValueError("The profile must contain at least one non-empty skill.")

    matched_skills = [
        skill for skill in unique_skills.values() if _contains_skill(description, skill)
    ]
    missing_skills = [
        skill for skill in unique_skills.values() if skill not in matched_skills
    ]
    skill_match = len(matched_skills) / len(unique_skills)
    title_match = _title_coverage(job.title, profile.desired_job_titles)
    score = round((skill_match * 80) + (title_match * 20))

    reasons = [
        f"{len(matched_skills)} of {len(unique_skills)} profile skills "
        "were explicitly found in the job title or description.",
        f"Job title covers {title_match:.0%} of the closest desired title.",
    ]
    return FitResult(
        score=score,
        skill_match=skill_match,
        title_match=title_match,
        matched_skills=matched_skills,
        missing_skills=missing_skills,
        meets_threshold=score >= minimum_score,
        reasons=reasons,
    )


def score_pending_jobs(
    profile: Profile,
    repository: JobRepository,
    minimum_score: int = 80,
) -> list[tuple[Job, FitResult]]:
    """Score discovered jobs using the deterministic compatibility scorer."""

    results = []
    for job in repository.list(JobStatus.PENDING_REVIEW):
        result = score_job(profile, job, minimum_score)
        updated_job = repository.save_evaluation(
            job.id,
            fit_score=result.score,
            matching_skills=result.matched_skills,
            missing_skills=result.missing_skills,
            tailored_summary="",
            tailored_cover_note="",
            should_apply=result.meets_threshold,
        )
        results.append((updated_job, result))
    return results


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Score discovered jobs using deterministic profile matching."
    )
    parser.add_argument("--profile", default="profile.json")
    parser.add_argument("--database", default="jobs.sqlite3")
    parser.add_argument("--minimum-score", type=int, default=80)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        profile = load_profile(Path(args.profile))
        repository = JobRepository(args.database)
        results = score_pending_jobs(profile, repository, args.minimum_score)
    except (OSError, ValueError, ValidationError, SQLAlchemyError) as error:
        print(f"Job scoring failed: {error}", file=sys.stderr)
        return 1

    qualified = sum(result.meets_threshold for _, result in results)
    print(
        f"Scored {len(results)} discovered jobs; {qualified} meet the "
        f"{args.minimum_score} threshold."
    )
    for job, result in results:
        print(f"{result.score:3} {'MATCH' if result.meets_threshold else 'BELOW'} "
              f"| {job.title} — {job.company} | {job.url}")
        if result.missing_skills:
            print(f"    Profile skills not mentioned: {', '.join(result.missing_skills)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
