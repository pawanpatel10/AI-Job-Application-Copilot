import json
from pathlib import Path

import pytest

from job_copilot.jobs import JobCreate, JobRepository, JobStatus
from job_copilot.profile import Profile
from job_copilot.scoring import score_job, score_pending_jobs


ROOT = Path(__file__).parents[1]


def load_example_profile() -> Profile:
    data = json.loads((ROOT / "profile.example.json").read_text(encoding="utf-8"))
    return Profile.model_validate(data)


def make_job(description: str, title: str = "Software Engineer") -> JobCreate:
    return JobCreate(
        title=title,
        company="Example Company",
        url="https://jobs.example.com/engineer",
        description=description,
    )


def test_score_reports_skill_and_title_evidence() -> None:
    profile = load_example_profile()
    job = make_job("Build services using Python and SQL.")

    result = score_job(profile, job)

    assert result.score == 100
    assert result.matched_skills == ["Python", "SQL"]
    assert result.missing_skills == []
    assert result.meets_threshold


def test_skill_matches_do_not_match_inside_other_words() -> None:
    profile = load_example_profile()
    job = make_job("Build services using CPython.")

    result = score_job(profile, job, minimum_score=0)

    assert "Python" not in result.matched_skills
    assert "Python" in result.missing_skills


def test_low_score_does_not_clear_threshold() -> None:
    profile = load_example_profile()
    result = score_job(profile, make_job("Build services."), minimum_score=80)

    assert result.score == 20
    assert not result.meets_threshold


def test_score_is_persisted_for_pending_jobs(tmp_path) -> None:
    repository = JobRepository(tmp_path / "jobs.db")
    repository.add(make_job("Build services using Python and SQL."))

    results = score_pending_jobs(load_example_profile(), repository)
    stored = repository.list()[0]

    assert len(results) == 1
    assert stored.fit_score == 100
    assert stored.missing_skills == []
    assert stored.status == JobStatus.QUEUED


@pytest.mark.parametrize("minimum_score", [-1, 101])
def test_invalid_threshold_is_rejected(minimum_score: int) -> None:
    with pytest.raises(ValueError, match="between 0 and 100"):
        score_job(
            load_example_profile(),
            make_job("Build services using Python and SQL."),
            minimum_score=minimum_score,
        )
