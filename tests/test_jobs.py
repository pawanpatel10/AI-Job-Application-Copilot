import pytest
from pydantic import ValidationError

from job_copilot.jobs import JobCreate, JobRepository, JobStatus


def make_job(*, url: str = "https://jobs.example.com/engineer") -> JobCreate:
    return JobCreate(
        title="Software Engineer",
        company="Example Company",
        url=url,
        description="Build reliable Python services.",
        location="Remote",
        work_mode="remote",
        fit_score=88,
        missing_skills=["Docker"],
    )


def test_add_and_get_job(tmp_path) -> None:
    repository = JobRepository(tmp_path / "jobs.db")

    created = repository.add(make_job())
    loaded = repository.get(created.id)

    assert loaded is not None
    assert loaded.title == "Software Engineer"
    assert loaded.status == JobStatus.PENDING_REVIEW
    assert loaded.missing_skills == ["Docker"]


def test_duplicate_urls_are_rejected(tmp_path) -> None:
    repository = JobRepository(tmp_path / "jobs.db")
    repository.add(make_job())

    with pytest.raises(ValueError, match="already exists"):
        repository.add(make_job())


def test_missing_job_returns_none(tmp_path) -> None:
    repository = JobRepository(tmp_path / "jobs.db")

    assert repository.get(999) is None


def test_list_filter_and_status_update(tmp_path) -> None:
    repository = JobRepository(tmp_path / "jobs.db")
    pending = repository.add(make_job())
    filled = repository.update_status(pending.id, JobStatus.FILLED)

    assert filled.status == JobStatus.FILLED
    assert repository.list(JobStatus.FILLED)[0].id == pending.id
    assert repository.list(JobStatus.PENDING_REVIEW) == []


def test_fit_score_must_be_in_range() -> None:
    data = make_job().model_dump()
    data["fit_score"] = 101

    with pytest.raises(ValidationError):
        JobCreate.model_validate(data)
