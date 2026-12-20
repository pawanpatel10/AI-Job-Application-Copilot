import csv
import json

import pytest

from job_copilot.export import export_jobs
from job_copilot.jobs import JobCreate, JobRepository, JobStatus


def make_repository(tmp_path):
    repository = JobRepository(tmp_path / "jobs.db")
    repository.add(
        JobCreate(
            title="Software Engineer",
            company="Example Company",
            url="https://jobs.example.com/engineer",
            description="Build Python services.",
            location="Remote",
            work_mode="remote",
            fit_score=90,
            missing_skills=["Docker"],
        )
    )
    return repository


def test_export_jobs_to_csv(tmp_path) -> None:
    repository = make_repository(tmp_path)
    output = tmp_path / "history.csv"

    count = export_jobs(repository, output)

    assert count == 1
    with output.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    assert rows[0]["title"] == "Software Engineer"
    assert rows[0]["fit_score"] == "90"
    assert rows[0]["missing_skills"] == "Docker"
    assert rows[0]["status"] == "DISCOVERED"


def test_export_jobs_to_json_and_filter_status(tmp_path) -> None:
    repository = make_repository(tmp_path)
    pending = repository.list()[0]
    repository.save_evaluation(
        pending.id,
        fit_score=90,
        matching_skills=["Python"],
        missing_skills=["Docker"],
        tailored_summary="",
        tailored_cover_note="",
        should_apply=True,
    )
    repository.mark_filled(pending.id)
    repository.update_status(pending.id, JobStatus.APPLIED)
    output = tmp_path / "history.json"

    count = export_jobs(
        repository,
        output,
        status=JobStatus.APPLIED,
        format="json",
    )

    assert count == 1
    rows = json.loads(output.read_text(encoding="utf-8"))
    assert rows[0]["status"] == "APPLIED"
    assert rows[0]["url"] == "https://jobs.example.com/engineer"


def test_export_rejects_unknown_format(tmp_path) -> None:
    repository = make_repository(tmp_path)

    with pytest.raises(ValueError, match="must be 'csv' or 'json'"):
        export_jobs(repository, tmp_path / "history.txt", format="xml")
