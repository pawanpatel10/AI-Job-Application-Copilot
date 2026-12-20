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
    scored = repository.update_status(pending.id, JobStatus.SCORED)
    queued = repository.update_status(scored.id, JobStatus.QUEUED)
    filled = repository.mark_filled(queued.id)

    assert filled.status == JobStatus.FILLED
    assert repository.list(JobStatus.FILLED)[0].id == pending.id
    assert repository.list(JobStatus.DISCOVERED) == []


def test_invalid_lifecycle_transition_is_rejected(tmp_path) -> None:
    repository = JobRepository(tmp_path / "jobs.db")
    discovered = repository.add(make_job())

    with pytest.raises(ValueError, match="Cannot transition"):
        repository.update_status(discovered.id, JobStatus.QUEUED)


def test_filled_status_requires_prefill_completion_method(tmp_path) -> None:
    repository = JobRepository(tmp_path / "jobs.db")
    discovered = repository.add(make_job())
    repository.save_evaluation(
        discovered.id,
        fit_score=88,
        matching_skills=["Python"],
        missing_skills=[],
        tailored_summary="",
        tailored_cover_note="",
        should_apply=True,
    )

    with pytest.raises(ValueError, match="completed browser autofill"):
        repository.update_status(discovered.id, JobStatus.FILLED)


def test_evaluation_persists_fit_and_routes_to_queue_or_rejection(tmp_path) -> None:
    repository = JobRepository(tmp_path / "jobs.db")
    queued = repository.add(make_job(url="https://jobs.example.com/queued"))
    rejected = repository.add(make_job(url="https://jobs.example.com/rejected"))

    queued_result = repository.save_evaluation(
        queued.id,
        fit_score=88,
        matching_skills=["Python"],
        missing_skills=["Docker"],
        tailored_summary="Experienced Python engineer.",
        tailored_cover_note="Python skills align.",
        should_apply=True,
    )
    rejected_result = repository.save_evaluation(
        rejected.id,
        fit_score=50,
        matching_skills=["Python"],
        missing_skills=["Docker"],
        tailored_summary="",
        tailored_cover_note="",
        should_apply=False,
    )

    assert queued_result.status == JobStatus.QUEUED
    assert queued_result.fit_score == 88
    assert queued_result.matching_skills == ["Python"]
    assert rejected_result.status == JobStatus.REJECTED


def test_legacy_jobs_are_migrated(tmp_path) -> None:
    import sqlite3

    database = tmp_path / "legacy.db"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TABLE jobs (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                company TEXT NOT NULL,
                url TEXT NOT NULL,
                description TEXT NOT NULL,
                location TEXT,
                work_mode TEXT,
                fit_score INTEGER,
                missing_skills TEXT,
                status TEXT NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO jobs
            VALUES (1, 'Software Engineer', 'Example', 'https://jobs.example.com/old',
                'Python services', 'Remote', 'remote', 82, '["Docker"]',
                'PENDING_REVIEW')"""
        )

    migrated = JobRepository(database).get(1)

    assert migrated is not None
    assert migrated.status == JobStatus.SCORED
    assert migrated.fit_score == 82
    assert migrated.missing_skills == ["Docker"]


def test_existing_job_records_gain_preference_mismatch_column(tmp_path) -> None:
    import sqlite3

    database = tmp_path / "existing.db"
    repository = JobRepository(database)
    created = repository.add(make_job())
    repository.engine.dispose()
    with sqlite3.connect(database) as connection:
        connection.execute(
            "ALTER TABLE job_records DROP COLUMN preference_mismatches"
        )

    migrated_repository = JobRepository(database)
    migrated = migrated_repository.get(created.id)

    assert migrated is not None
    assert migrated.preference_mismatches == []


def test_fit_score_must_be_in_range() -> None:
    data = make_job().model_dump()
    data["fit_score"] = 101

    with pytest.raises(ValidationError):
        JobCreate.model_validate(data)
