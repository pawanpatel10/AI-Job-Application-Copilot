import pytest

from job_copilot import ingestion
from job_copilot.ingestion import JobSourceError, html_to_text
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


def test_html_to_text_preserves_sections_and_bullets() -> None:
    description = (
        "<div><p><strong>Why join us</strong></p><p>Build reliable services.</p>"
        "<ul><li>Own projects</li><li>Work with the team</li></ul></div>"
    )

    assert html_to_text(description) == (
        "Why join us\n\nBuild reliable services.\n\n"
        "- Own projects\n- Work with the team"
    )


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


def test_ashby_listings_are_normalized(monkeypatch) -> None:
    monkeypatch.setattr(
        ingestion,
        "_fetch_json",
        lambda url, timeout: {
            "jobs": [
                {
                    "title": "Platform Engineer",
                    "jobUrl": "https://jobs.ashbyhq.com/acme/42",
                    "location": "Remote - India",
                    "workplaceType": "Remote",
                    "descriptionHtml": "<p>Build platform services.</p>",
                }
            ]
        },
    )

    jobs = ingestion.fetch_ashby_jobs("acme", "Acme")

    assert len(jobs) == 1
    assert jobs[0].title == "Platform Engineer"
    assert jobs[0].company == "Acme"
    assert jobs[0].work_mode == "Remote"
    assert jobs[0].description == "Build platform services."


def test_ingestion_cli_imports_ashby_board(monkeypatch, tmp_path, capsys) -> None:
    job = JobCreate(
        title="Platform Engineer",
        company="Acme",
        url="https://jobs.ashbyhq.com/acme/42",
        description="Build platform services.",
    )
    calls = {}
    monkeypatch.setattr(
        ingestion.JobRepository,
        "__init__",
        lambda self, path: calls.update(database=path),
    )

    def fake_fetch_ashby(board_name, company_name, timeout):
        calls.update(
            board_name=board_name,
            company_name=company_name,
            timeout=timeout,
        )
        return [job]

    monkeypatch.setattr(ingestion, "fetch_ashby_jobs", fake_fetch_ashby)
    monkeypatch.setattr(
        ingestion,
        "ingest_jobs",
        lambda jobs, repository: ingestion.IngestionResult(1, 1, 0),
    )

    result = ingestion.main(
        [
            "ashby",
            "--board-name",
            "acme",
            "--company",
            "Acme",
            "--database",
            str(tmp_path / "jobs.sqlite3"),
        ]
    )

    assert result == 0
    assert calls["board_name"] == "acme"
    assert calls["company_name"] == "Acme"
    assert "added 1" in capsys.readouterr().out


def test_remotive_listings_are_normalized(monkeypatch) -> None:
    monkeypatch.setattr(
        ingestion,
        "_fetch_json",
        lambda url, timeout: {
            "jobs": [
                {
                    "title": "Backend Engineer",
                    "company_name": "Acme",
                    "url": "https://remotive.com/remote-jobs/software-dev/backend-engineer-42",
                    "candidate_required_location": "India",
                    "salary": "$90,000 - $120,000",
                    "description": "<p>Build <b>reliable</b> services.</p>",
                }
            ]
        },
    )

    jobs = ingestion.fetch_remotive_jobs()

    assert len(jobs) == 1
    assert jobs[0].title == "Backend Engineer"
    assert jobs[0].company == "Acme"
    assert jobs[0].location == "India"
    assert jobs[0].work_mode == "Remote"
    assert jobs[0].salary_info == "$90,000 - $120,000"
    assert jobs[0].description == "Build reliable services."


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


def test_fetch_and_score_sources_saves_discovered_when_profile_missing(
    tmp_path, monkeypatch
) -> None:
    import json
    from job_copilot.jobs import JobStatus

    sources_path = tmp_path / "sources.json"
    sources_path.write_text(
        json.dumps(
            {
                "greenhouse": [{"company_name": "Acme", "board_token": "acme"}],
                "lever": [],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        ingestion,
        "_fetch_json",
        lambda url, timeout: {
            "jobs": [
                {
                    "title": "Backend Engineer",
                    "absolute_url": "https://boards.greenhouse.io/acme/jobs/1",
                    "location": {"name": "Remote"},
                    "content": "<p>Build Python services.</p>",
                }
            ]
        },
    )

    repository = JobRepository(tmp_path / "jobs.db")
    result = ingestion.fetch_and_score_sources(sources_path, None, repository)

    assert result.fetched == 1
    assert result.added == 1
    assert result.queued == 0
    assert result.rejected == 0
    assert "profile.json not found" in result.scoring_errors[0]
    assert len(repository.list(JobStatus.DISCOVERED)) == 1


def test_india_only_source_filter_keeps_only_india_locations(monkeypatch) -> None:
    monkeypatch.setattr(
        ingestion,
        "_fetch_json",
        lambda url, timeout: {
            "jobs": [
                {
                    "title": "Backend Engineer",
                    "absolute_url": "https://boards.greenhouse.io/acme/jobs/1",
                    "location": {"name": "Bengaluru, India"},
                    "content": "<p>Build Python services.</p>",
                },
                {
                    "title": "Backend Engineer",
                    "absolute_url": "https://boards.greenhouse.io/acme/jobs/2",
                    "location": {"name": "San Francisco, CA"},
                    "content": "<p>Build Python services.</p>",
                },
            ]
        },
    )

    config = ingestion.JobSourcesConfig(
        india_only=True,
        greenhouse=[ingestion.GreenhouseSource(company_name="Acme", board_token="acme")],
    )
    jobs, errors = ingestion.fetch_from_sources(config)

    assert not errors
    assert len(jobs) == 1
    assert jobs[0].location == "Bengaluru, India"


def test_ashby_listings_are_normalized(monkeypatch) -> None:
    monkeypatch.setattr(
        ingestion,
        "_fetch_json",
        lambda url, timeout: {
            "jobs": [
                {
                    "title": "Platform Engineer",
                    "jobUrl": "https://jobs.ashbyhq.com/acme/123",
                    "location": "Bengaluru, India",
                    "workplaceType": "Hybrid",
                    "descriptionPlain": "Build reliable Python systems.",
                }
            ]
        },
    )

    jobs = ingestion.fetch_ashby_jobs("acme", "Acme")

    assert len(jobs) == 1
    assert jobs[0].title == "Platform Engineer"
    assert jobs[0].company_name == "Acme"
    assert jobs[0].location == "Bengaluru, India"
    assert jobs[0].work_mode == "Hybrid"
    assert jobs[0].job_description == "Build reliable Python systems."


def test_ingest_jobs_deduplicates_tracking_query_params(tmp_path) -> None:
    repository = JobRepository(tmp_path / "jobs.db")
    first = JobCreate(
        title="Backend Engineer",
        company="Acme",
        url="https://boards.greenhouse.io/acme/jobs/42?utm_source=linkedin&gh_src=abc",
        description="Build software.",
    )
    second = JobCreate(
        title="Backend Engineer",
        company="Acme",
        url="https://boards.greenhouse.io/acme/jobs/42",
        description="Build software.",
    )

    result = ingestion.ingest_jobs([first, second], repository)

    assert result.added == 1
    assert result.skipped_duplicates == 1
    assert str(repository.list()[0].job_url) == "https://boards.greenhouse.io/acme/jobs/42"


def test_remotive_and_arbeitnow_listings_are_normalized(monkeypatch) -> None:
    def fake_fetch(url: str, timeout: float):
        if "remotive.com" in url:
            return {
                "jobs": [
                    {
                        "title": "Remote Python Dev",
                        "company_name": "RemoteCo",
                        "url": "https://remotive.com/remote-jobs/1",
                        "candidate_required_location": "Worldwide",
                        "salary": "$90k - $120k",
                        "description": "<p>Build APIs.</p>",
                    }
                ]
            }
        return {
            "data": [
                {
                    "title": "Cloud Engineer",
                    "company_name": "EuroTech",
                    "url": "https://arbeitnow.com/jobs/1",
                    "location": "Berlin",
                    "remote": True,
                    "description": "<p>Manage Kubernetes.</p>",
                }
            ]
        }

    monkeypatch.setattr(ingestion, "_fetch_json", fake_fetch)

    remotive_jobs = ingestion.fetch_remotive_jobs()
    arbeitnow_jobs = ingestion.fetch_arbeitnow_jobs()

    assert len(remotive_jobs) == 1
    assert remotive_jobs[0].work_mode == "Remote"
    assert remotive_jobs[0].salary_info == "$90k - $120k"

    assert len(arbeitnow_jobs) == 1
    assert arbeitnow_jobs[0].company_name == "EuroTech"
    assert arbeitnow_jobs[0].work_mode == "Remote"


def test_adzuna_skips_when_keys_missing_and_fetches_when_configured(monkeypatch) -> None:
    monkeypatch.delenv("ADZUNA_APP_ID", raising=False)
    monkeypatch.delenv("ADZUNA_APP_KEY", raising=False)

    jobs_no_keys, errors_no_keys = ingestion.fetch_from_sources(
        ingestion.JobSourcesConfig(adzuna=True)
    )
    assert jobs_no_keys == []
    assert errors_no_keys == []

    monkeypatch.setenv("ADZUNA_APP_ID", "demo-id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "demo-key")
    monkeypatch.setattr(
        ingestion,
        "_fetch_json",
        lambda url, timeout: {
            "results": [
                {
                    "title": "Python Developer",
                    "company": {"display_name": "IndiaTech"},
                    "location": {"display_name": "Bengaluru, Karnataka"},
                    "redirect_url": "https://www.adzuna.in/land/ad/123",
                    "description": "Build FastAPI services.",
                    "salary_min": 1200000,
                    "salary_max": 1800000,
                }
            ]
        },
    )

    jobs, errors = ingestion.fetch_from_sources(
        ingestion.JobSourcesConfig(
            adzuna=True,
            location_keywords=["Bengaluru", "Remote"],
        )
    )
    assert not errors
    assert len(jobs) == 1
    assert jobs[0].company_name == "IndiaTech"
    assert jobs[0].salary_info == "INR 1200000-1800000 per year"


def test_job_type_filter_separates_internships_and_full_time(monkeypatch) -> None:
    monkeypatch.setattr(
        ingestion,
        "_fetch_json",
        lambda url, timeout: {
            "jobs": [
                {
                    "title": "Software Engineering Intern",
                    "absolute_url": "https://boards.greenhouse.io/acme/jobs/1",
                    "location": {"name": "Bengaluru, India"},
                    "content": "<p>Summer internship.</p>",
                },
                {
                    "title": "Backend Software Engineer",
                    "absolute_url": "https://boards.greenhouse.io/acme/jobs/2",
                    "location": {"name": "Bengaluru, India"},
                    "content": "<p>Full-time role.</p>",
                },
            ]
        },
    )

    interns, _ = ingestion.fetch_from_sources(
        ingestion.JobSourcesConfig(
            job_type="internship",
            greenhouse=[ingestion.GreenhouseSource(company_name="Acme", board_token="acme")],
        )
    )
    full_time, _ = ingestion.fetch_from_sources(
        ingestion.JobSourcesConfig(
            job_type="full_time",
            greenhouse=[ingestion.GreenhouseSource(company_name="Acme", board_token="acme")],
        )
    )

    assert [j.job_title for j in interns] == ["Software Engineering Intern"]
    assert [j.job_title for j in full_time] == ["Backend Software Engineer"]


def test_remotive_source_is_optional_and_respects_india_filter(monkeypatch) -> None:
    monkeypatch.setattr(
        ingestion,
        "fetch_remotive_jobs",
        lambda timeout: [
            JobCreate(
                title="Remote Engineer",
                company="Acme",
                url="https://remotive.com/remote-jobs/remote-engineer",
                description="Build software.",
                location="Worldwide",
                work_mode="Remote",
            ),
            JobCreate(
                title="India Engineer",
                company="Acme",
                url="https://remotive.com/remote-jobs/india-engineer",
                description="Build software.",
                location="India",
                work_mode="Remote",
            ),
        ],
    )

    jobs, errors = ingestion.fetch_from_sources(
        ingestion.JobSourcesConfig(remotive=True, india_only=True)
    )

    assert not errors
    assert [job.title for job in jobs] == ["India Engineer"]
