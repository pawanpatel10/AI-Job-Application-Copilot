import pytest

from job_copilot import ingestion
from job_copilot.ingestion import JobSourceError
from job_copilot.jobs import JobCreate, JobRepository


def test_greenhouse_listings_are_normalized(monkeypatch) -> None:
    monkeypatch.setattr(
        ingestion,
        "_fetch_json",
        lambda url, timeout: {
            "jobs": [
                {
                    "title": "Backend Engineer",
                    "absolute_url": "https://boards.greenhouse.io/acme/jobs/42",
                    "location": {"name": "Remote - US"},
                    "content": "<p>Build <b>reliable</b> services.</p>",
                }
            ]
        },
    )

    jobs = ingestion.fetch_greenhouse_jobs("acme", "Acme", timeout=2)

    assert len(jobs) == 1
    assert jobs[0].title == "Backend Engineer"
    assert jobs[0].company == "Acme"
    assert jobs[0].location == "Remote - US"
    assert jobs[0].description == "Build reliable services."


def test_lever_listings_are_normalized(monkeypatch) -> None:
    monkeypatch.setattr(
        ingestion,
        "_fetch_json",
        lambda url, timeout: [
            {
                "text": "Data Engineer",
                "hostedUrl": "https://jobs.lever.co/acme/42",
                "categories": {"location": "Toronto"},
                "description": "<div>Work with data.</div>",
            }
        ],
    )

    jobs = ingestion.fetch_lever_jobs("acme", "Acme")

    assert len(jobs) == 1
    assert jobs[0].title == "Data Engineer"
    assert jobs[0].description == "Work with data."
    assert jobs[0].location == "Toronto"


def test_invalid_source_response_fails_explicitly(monkeypatch) -> None:
    monkeypatch.setattr(ingestion, "_fetch_json", lambda url, timeout: {"roles": []})

    with pytest.raises(JobSourceError, match="jobs list"):
        ingestion.fetch_greenhouse_jobs("acme", "Acme")


def test_ingestion_skips_duplicates_across_repeated_scans(tmp_path) -> None:
    repository = JobRepository(tmp_path / "jobs.db")
    job = JobCreate(
        title="Engineer",
        company="Acme",
        url="https://boards.greenhouse.io/acme/jobs/42",
        description="Build software.",
    )
    first = ingestion.ingest_jobs([job], repository)
    second = ingestion.ingest_jobs([job], repository)

    assert (first.added, first.skipped_duplicates) == (1, 0)
    assert (second.added, second.skipped_duplicates) == (0, 1)
    assert len(repository.list()) == 1
