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


def test_fetch_and_score_sources_isolates_board_errors_and_scores_new_jobs(
    tmp_path, monkeypatch
) -> None:
    import json
    from types import SimpleNamespace
    from job_copilot.config import Settings
    from job_copilot.jobs import JobStatus
    from job_copilot.matcher import _FitDraft
    from job_copilot.profile import Profile

    sources_path = tmp_path / "sources.json"
    sources_path.write_text(
        json.dumps(
            {
                "greenhouse": [
                    {"company_name": "BrokenCo", "board_token": "broken"},
                ],
                "lever": [
                    {"company_name": "GoodCo", "site": "goodco"},
                ],
            }
        ),
        encoding="utf-8",
    )

    def fake_fetch_json(url: str, timeout: float):
        if "greenhouse" in url:
            raise JobSourceError("HTTP 404")
        return [
            {
                "text": "Software Engineer",
                "hostedUrl": "https://jobs.lever.co/goodco/1",
                "categories": {},
                "descriptionPlain": "Build Python services.",
            }
        ]

    monkeypatch.setattr(ingestion, "_fetch_json", fake_fetch_json)

    class AgentStub:
        def run_sync(self, prompt: str):
            return SimpleNamespace(
                output=_FitDraft(
                    fit_score=90,
                    matching_skills=["Python"],
                    missing_skills=[],
                )
            )

    monkeypatch.setattr("job_copilot.matcher._agent", lambda _settings: AgentStub())

    profile_data = json.loads(
        (tmp_path.parent.parent / "profile.example.json"
         if (tmp_path.parent.parent / "profile.example.json").exists()
         else __import__("pathlib").Path(__file__).parents[1] / "profile.example.json"
        ).read_text(encoding="utf-8")
    )
    profile = Profile.model_validate(profile_data)
    repository = JobRepository(tmp_path / "jobs.db")
    settings = Settings(
        database_path=str(tmp_path / "jobs.db"),
        minimum_fit_score=75,
        ollama_base_url="http://127.0.0.1:11434/v1",
        ollama_model="qwen3",
    )

    first = ingestion.fetch_and_score_sources(
        sources_path, profile, repository, settings=settings
    )
    assert first.fetched == 1
    assert first.added == 1
    assert first.duplicates == 0
    assert first.queued == 1
    assert first.rejected == 0
    assert len(first.board_errors) == 1
    assert "BrokenCo" in first.board_errors[0]
    assert repository.list(JobStatus.QUEUED)[0].job_title == "Software Engineer"

    second = ingestion.fetch_and_score_sources(
        sources_path, profile, repository, settings=settings
    )
    assert second.fetched == 1
    assert second.added == 0
    assert second.duplicates == 1
    assert second.queued == 0
