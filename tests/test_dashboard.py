import json
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from job_copilot.dashboard import create_dashboard_server
from job_copilot.jobs import JobCreate, JobRepository, JobStatus


@pytest.fixture
def dashboard(tmp_path):
    repository = JobRepository(tmp_path / "jobs.db")
    profile_path = tmp_path / "profile.json"
    profile_path.write_text("{}", encoding="utf-8")
    prefill_calls = []
    server = create_dashboard_server(
        repository,
        profile_path,
        port=0,
        prefill_runner=prefill_calls.append,
    )
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    host, port = server.server_address[:2]
    try:
        yield repository, profile_path, f"http://{host}:{port}", prefill_calls
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def add_job(repository: JobRepository):
    return repository.add(
        JobCreate(
            title="Software Engineer",
            company="Example Company",
            url="https://jobs.example.com/engineer",
            description="Build Python services.",
        )
    )


def test_dashboard_serves_local_review_page(dashboard) -> None:
    _repository, _profile_path, base_url, _prefill_calls = dashboard

    with urlopen(f"{base_url}/") as response:
        page = response.read().decode("utf-8")

    assert "Job Application Copilot" in page
    assert "Open local prefill demo" in page


def post_json(url: str, data: object):
    request = Request(
        url,
        data=json.dumps(data).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    return urlopen(request)


def test_dashboard_lists_saved_jobs(dashboard) -> None:
    repository, _profile_path, base_url, _prefill_calls = dashboard
    job = add_job(repository)

    with urlopen(f"{base_url}/api/jobs") as response:
        result = json.load(response)

    assert result["jobs"][0]["id"] == job.id
    assert result["jobs"][0]["status"] == JobStatus.PENDING_REVIEW.value


def test_dashboard_updates_status_and_rejects_invalid_status(dashboard) -> None:
    repository, _profile_path, base_url, _prefill_calls = dashboard
    job = add_job(repository)

    with post_json(f"{base_url}/api/jobs/{job.id}/status", {"status": "APPLIED"}) as response:
        result = json.load(response)
    assert result["job"]["status"] == "APPLIED"

    with pytest.raises(HTTPError) as error:
        post_json(f"{base_url}/api/jobs/{job.id}/status", {"status": "SUBMITTED"})
    assert error.value.code == 400


def test_prefill_action_uses_profile_and_marks_job_filled(dashboard) -> None:
    repository, profile_path, base_url, prefill_calls = dashboard
    job = add_job(repository)

    with post_json(f"{base_url}/api/jobs/{job.id}/prefill", {}) as response:
        result = json.load(response)

    assert result["job"]["status"] == JobStatus.FILLED.value
    assert repository.get(job.id).status == JobStatus.FILLED
    assert prefill_calls == [profile_path]
