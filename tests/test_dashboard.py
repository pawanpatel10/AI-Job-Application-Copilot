import json
import threading
from urllib.parse import quote
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from playwright.sync_api import sync_playwright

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


def test_dashboard_summary_uses_status_counts_and_average_score(dashboard) -> None:
    repository, _profile_path, base_url, _prefill_calls = dashboard
    pending = add_job(repository)
    filled = repository.add(
        JobCreate(
            title="Data Engineer",
            company="Example Company",
            url="https://jobs.example.com/data",
            description="Build data pipelines.",
            fit_score=70,
        )
    )
    repository.update_status(pending.id, JobStatus.FILLED)
    repository.update_status(filled.id, JobStatus.APPLIED)

    with urlopen(f"{base_url}/api/summary") as response:
        summary = json.load(response)

    assert summary["total"] == 2
    assert summary["average_fit_score"] == 70.0
    assert summary["by_status"] == {
        "PENDING_REVIEW": 0,
        "FILLED": 1,
        "APPLIED": 1,
    }


def test_dashboard_exports_filtered_jobs(dashboard) -> None:
    repository, _profile_path, base_url, _prefill_calls = dashboard
    job = add_job(repository)
    repository.update_status(job.id, JobStatus.APPLIED)

    with urlopen(
        f"{base_url}/api/jobs/export.json?status={quote('APPLIED')}"
    ) as response:
        rows = json.load(response)
        assert response.headers["Content-Disposition"].startswith("attachment")

    assert len(rows) == 1
    assert rows[0]["id"] == job.id
    assert rows[0]["status"] == "APPLIED"

    with urlopen(f"{base_url}/api/jobs/export.csv") as response:
        content = response.read().decode("utf-8")
    assert "title,company,url" in content


def test_dashboard_updates_status_and_rejects_invalid_status(dashboard) -> None:
    repository, _profile_path, base_url, _prefill_calls = dashboard
    job = add_job(repository)

    with pytest.raises(HTTPError) as unconfirmed:
        post_json(
            f"{base_url}/api/jobs/{job.id}/status",
            {"status": "APPLIED"},
        )
    assert unconfirmed.value.code == 400
    assert repository.get(job.id).status == JobStatus.PENDING_REVIEW

    with post_json(
        f"{base_url}/api/jobs/{job.id}/status",
        {"status": "APPLIED", "submission_confirmed": True},
    ) as response:
        result = json.load(response)
    assert result["job"]["status"] == "APPLIED"

    with pytest.raises(HTTPError) as error:
        post_json(f"{base_url}/api/jobs/{job.id}/status", {"status": "SUBMITTED"})
    assert error.value.code == 400


def test_dashboard_filters_by_status(dashboard) -> None:
    repository, _profile_path, base_url, _prefill_calls = dashboard
    pending = add_job(repository)
    filled = repository.add(
        JobCreate(
            title="Data Engineer",
            company="Example Company",
            url="https://jobs.example.com/data",
            description="Build data pipelines.",
        )
    )
    repository.update_status(filled.id, JobStatus.FILLED)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(base_url)
            page.get_by_text(pending.title, exact=True).wait_for()
            page.get_by_label("Filter jobs by status").select_option("FILLED")

            assert page.get_by_text(filled.title, exact=True).is_visible()
            page.get_by_text(pending.title, exact=True).wait_for(state="detached")
        finally:
            browser.close()


def test_dashboard_requires_confirmation_before_applied(dashboard) -> None:
    repository, _profile_path, base_url, _prefill_calls = dashboard
    job = add_job(repository)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(base_url)
            page.get_by_text(job.title, exact=True).wait_for()
            page.get_by_label(
                f"Status for {job.title} at {job.company}"
            ).select_option("APPLIED")
            page.on("dialog", lambda dialog: dialog.dismiss())
            page.get_by_role("button", name="Save status").click()

            assert repository.get(job.id).status == JobStatus.PENDING_REVIEW
            assert "Status unchanged" in page.locator("#message").inner_text()
        finally:
            browser.close()


def test_prefill_action_uses_profile_and_marks_job_filled(dashboard) -> None:
    repository, profile_path, base_url, prefill_calls = dashboard
    job = add_job(repository)

    with post_json(f"{base_url}/api/jobs/{job.id}/prefill", {}) as response:
        result = json.load(response)

    assert result["job"]["status"] == JobStatus.FILLED.value
    assert repository.get(job.id).status == JobStatus.FILLED
    assert prefill_calls == [profile_path]
