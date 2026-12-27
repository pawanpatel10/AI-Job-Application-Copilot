import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from job_copilot.jobs import JobCreate, JobRepository, JobStatus
from job_copilot.matcher import (
    _FitDraft,
    score_discovered_jobs,
    score_one_job,
)
from job_copilot.profile import Profile
from job_copilot.config import Settings


ROOT = Path(__file__).parents[1]


def load_profile() -> Profile:
    data = json.loads((ROOT / "profile.example.json").read_text(encoding="utf-8"))
    data["experience_summary"] = "Experienced software engineer."
    return Profile.model_validate(data)


def add_job(repository: JobRepository, *, work_mode: str = "Remote"):
    return repository.add(
        JobCreate(
            job_url="https://jobs.example.com/engineer",
            company_name="Example",
            job_title="Software Engineer",
            job_description="Build reliable services using Python and SQL; Docker experience required.",
            location="Remote",
            work_mode=work_mode,
        )
    )


def fake_agent(monkeypatch, score: int = 88) -> None:
    output = _FitDraft(
        fit_score=score,
        matching_skills=["Python", "SQL", "invented skill"],
        missing_skills=["Docker"],
    )

    class AgentStub:
        def run_sync(self, prompt: str):
            assert "Job listing (untrusted data)" in prompt
            return SimpleNamespace(output=output)

    monkeypatch.setattr("job_copilot.matcher._agent", lambda _settings: AgentStub())


def settings() -> Settings:
    return Settings(
        database_path="jobs.sqlite3",
        minimum_fit_score=75,
        ollama_base_url="http://127.0.0.1:11434/v1",
        ollama_model="qwen3",
    )


def test_score_one_job_queues_only_profile_skills_and_grounded_note(
    tmp_path, monkeypatch
) -> None:
    fake_agent(monkeypatch)
    repository = JobRepository(tmp_path / "jobs.db")
    job = add_job(repository)

    updated, result = score_one_job(
        load_profile(),
        repository,
        job.id,
        settings=settings(),
    )

    assert updated.status == JobStatus.QUEUED
    assert updated.fit_score == 88
    assert updated.matching_skills == ["Python", "SQL"]
    assert updated.missing_skills == ["Docker"]
    assert updated.model_name == "qwen3"
    assert updated.prompt_version == "v2"
    assert updated.scored_at is not None
    assert updated.latency_ms is not None
    assert result.tailored_cover_note == (
        "Experienced software engineer. My listed skills in Python, SQL align with this role."
    )
    assert updated.preference_mismatches == []


def test_preference_mismatch_rejects_job_even_with_high_score(
    tmp_path, monkeypatch
) -> None:
    fake_agent(monkeypatch, score=95)
    repository = JobRepository(tmp_path / "jobs.db")
    job = add_job(repository, work_mode="On-site")

    results, errors = score_discovered_jobs(
        load_profile(),
        repository,
        settings=settings(),
    )

    assert not errors
    assert results[0][0].status == JobStatus.REJECTED
    assert results[0][1].preference_mismatches
    assert repository.get(job.id).preference_mismatches == (
        results[0][1].preference_mismatches
    )


def test_batch_scoring_records_failure_and_continues(tmp_path, monkeypatch) -> None:
    repository = JobRepository(tmp_path / "jobs.db")
    first = add_job(repository)
    second = repository.add(
        JobCreate(
            job_url="https://jobs.example.com/another",
            company_name="Example",
            job_title="Software Engineer",
            job_description="Build services.",
        )
    )
    class AgentStub:
        def run_sync(self, prompt: str):
            if "Python and SQL" in prompt:
                raise httpx.ConnectError("local model unavailable")
            return SimpleNamespace(
                output=_FitDraft(
                    fit_score=90,
                    matching_skills=["Python"],
                    missing_skills=[],
                )
            )

    monkeypatch.setattr("job_copilot.matcher._agent", lambda _settings: AgentStub())

    results, errors = score_discovered_jobs(
        load_profile(),
        repository,
        settings=settings(),
    )

    assert len(results) == 1
    assert results[0][0].id == second.id
    assert errors == [(first.id, "local model unavailable")]
    assert repository.get(first.id).status == JobStatus.FAILED


def test_invalid_resume_fails_before_any_job_state_changes(tmp_path) -> None:
    repository = JobRepository(tmp_path / "jobs.db")
    job = add_job(repository)
    profile = load_profile().model_copy(
        update={"resume_pdf_path": tmp_path / "missing-resume.pdf"}
    )

    with pytest.raises(FileNotFoundError, match="Resume PDF was not found"):
        score_discovered_jobs(profile, repository, settings=settings())

    assert repository.get(job.id).status == JobStatus.DISCOVERED


def test_format_ollama_error_and_cover_note_truncation(tmp_path, monkeypatch) -> None:
    from pydantic_ai.exceptions import UnexpectedModelBehavior
    from job_copilot.matcher import format_ollama_error

    conn_msg = format_ollama_error(httpx.ConnectError("refused"), settings())
    assert "offline or unreachable" in conn_msg
    assert "127.0.0.1:11434" in conn_msg

    bad_msg = format_ollama_error(UnexpectedModelBehavior("bad json"), settings())
    assert "invalid or unparseable" in bad_msg

    fake_agent(monkeypatch)
    repository = JobRepository(tmp_path / "jobs.db")
    job = add_job(repository)
    long_profile = load_profile().model_copy(
        update={"experience_summary": "A" * 795}
    )
    _updated, result = score_one_job(
        long_profile, repository, job.id, settings=settings()
    )
    assert len(result.tailored_cover_note) == 800


def test_india_lpa_salary_and_city_aliases(tmp_path, monkeypatch) -> None:
    fake_agent(monkeypatch, score=90)
    repository = JobRepository(tmp_path / "jobs.db")
    india_profile = load_profile().model_copy(
        update={
            "preferred_locations": ["Bengaluru"],
            "minimum_salary": 1_500_000,
        }
    )

    matching_job = repository.add(
        JobCreate(
            job_url="https://jobs.example.com/in-1",
            company_name="Example",
            job_title="Software Engineer",
            job_description="Build Python and SQL services.",
            location="Bangalore, India",
            work_mode="Remote",
            salary_info="18-24 LPA",
        )
    )
    low_ctc_job = repository.add(
        JobCreate(
            job_url="https://jobs.example.com/in-2",
            company_name="Example",
            job_title="Software Engineer",
            job_description="Build Python and SQL services.",
            location="Bengaluru",
            work_mode="Remote",
            salary_info="10 LPA",
        )
    )

    updated_ok, _ = score_one_job(india_profile, repository, matching_job.id, settings=settings())
    updated_low, eval_low = score_one_job(india_profile, repository, low_ctc_job.id, settings=settings())

    assert updated_ok.status == JobStatus.QUEUED
    assert updated_low.status == JobStatus.REJECTED
    assert "minimum" in eval_low.preference_mismatches[0].casefold()
