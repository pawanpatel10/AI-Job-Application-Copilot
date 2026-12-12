import json
import threading
from urllib.parse import quote
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
import httpx
from playwright.sync_api import sync_playwright

from job_copilot.dashboard import create_dashboard_server
from job_copilot.jobs import JobCreate, JobRepository, JobStatus


@pytest.fixture
def dashboard(tmp_path):
    repository = JobRepository(tmp_path / "jobs.db")
    profile_path = tmp_path / "profile.json"
    profile_path.write_text("{}", encoding="utf-8")
    prefill_calls = []

    def prefill_runner(path, job_url):
        prefill_calls.append((path, job_url))
        return not job_url.endswith("/cancel")

    def score_runner(_path, repository, job_id):
        stored_job = repository.get(job_id)
        if stored_job is None:
            raise KeyError(job_id)
        if stored_job.title == "Broken role":
            raise httpx.ConnectError("local model unavailable")
        return repository.save_evaluation(
            job_id,
            fit_score=86,
            matching_skills=["Python"],
            missing_skills=[],
            tailored_summary="",
            tailored_cover_note="",
            should_apply=True,
        )

    server = create_dashboard_server(
        repository,
        profile_path,
        port=0,
        prefill_runner=prefill_runner,
        score_runner=score_runner,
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


def queue_job(
    repository: JobRepository,
    job,
    score: int = 80,
    preference_mismatches: list[str] | None = None,
):
    return repository.save_evaluation(
        job.id,
        fit_score=score,
        matching_skills=["Python"],
        missing_skills=[],
        tailored_summary="",
        tailored_cover_note="",
        should_apply=True,
        preference_mismatches=preference_mismatches,
    )


def test_dashboard_serves_local_review_page(dashboard) -> None:
    _repository, _profile_path, base_url, _prefill_calls = dashboard

    with urlopen(f"{base_url}/") as response:
        page = response.read().decode("utf-8")

    assert "Job Application Copilot" in page
    assert "Open application and prefill" in page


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
    assert result["jobs"][0]["status"] == JobStatus.DISCOVERED.value


def test_dashboard_displays_persisted_preference_notes(dashboard) -> None:
    repository, _profile_path, base_url, _prefill_calls = dashboard
    job = add_job(repository)
    queue_job(
        repository,
        job,
        preference_mismatches=["Work mode 'On-site' is not preferred."],
    )

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(base_url)
            assert page.get_by_text(
                "Preference notes: Work mode 'On-site' is not preferred."
            ).is_visible()
        finally:
            browser.close()


def test_dashboard_adds_and_scores_pasted_job_description(dashboard) -> None:
    repository, _profile_path, base_url, _prefill_calls = dashboard

    with post_json(
        f"{base_url}/api/jobs",
        {
            "job_url": "https://jobs.example.com/pasted",
            "company_name": "Example",
            "job_title": "Software Engineer",
            "job_description": "Build Python services.",
            "location": "Remote",
            "work_mode": "Remote",
        },
    ) as response:
        created = json.load(response)["job"]
        assert response.status == 201

    with post_json(f"{base_url}/api/jobs/{created['id']}/score", {}) as response:
        scored = json.load(response)["job"]

    assert scored["status"] == JobStatus.QUEUED.value
    assert scored["fit_score"] == 86
    assert repository.get(created["id"]).status == JobStatus.QUEUED


def test_dashboard_rejects_duplicate_job_url(dashboard) -> None:
    _repository, _profile_path, base_url, _prefill_calls = dashboard
    add_job(_repository)

    with pytest.raises(HTTPError) as duplicate:
        post_json(
            f"{base_url}/api/jobs",
            {
                "job_url": "https://jobs.example.com/engineer",
                "company_name": "Example Company",
                "job_title": "Software Engineer",
                "job_description": "Build Python services.",
            },
        )

    assert duplicate.value.code == 409


def test_dashboard_marks_failed_score_attempt(dashboard) -> None:
    repository, _profile_path, base_url, _prefill_calls = dashboard
    job = repository.add(
        JobCreate(
            title="Broken role",
            company="Example",
            url="https://jobs.example.com/broken",
            description="A posting for model error handling.",
        )
    )

    with pytest.raises(HTTPError) as failed:
        post_json(f"{base_url}/api/jobs/{job.id}/score", {})

    assert failed.value.code == 502
    assert repository.get(job.id).status == JobStatus.FAILED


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
    queue_job(repository, pending)
    queue_job(repository, filled, 70)
    repository.mark_filled(filled.id)
    repository.update_status(filled.id, JobStatus.APPLIED)

    with urlopen(f"{base_url}/api/summary") as response:
        summary = json.load(response)

    assert summary["total"] == 2
    assert summary["average_fit_score"] == 75.0
    assert summary["by_status"]["QUEUED"] == 1
    assert summary["by_status"]["APPLIED"] == 1


def test_dashboard_exports_filtered_jobs(dashboard) -> None:
    repository, _profile_path, base_url, _prefill_calls = dashboard
    job = add_job(repository)
    queue_job(repository, job)
    repository.mark_filled(job.id)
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
    queue_job(repository, job)
    repository.mark_filled(job.id)

    with pytest.raises(HTTPError) as unconfirmed:
        post_json(
            f"{base_url}/api/jobs/{job.id}/status",
            {"status": "APPLIED"},
        )
    assert unconfirmed.value.code == 400
    assert repository.get(job.id).status == JobStatus.FILLED

    with post_json(
        f"{base_url}/api/jobs/{job.id}/status",
        {"status": "APPLIED", "submission_confirmed": True},
    ) as response:
        result = json.load(response)
    assert result["job"]["status"] == "APPLIED"

    with pytest.raises(HTTPError) as error:
        post_json(f"{base_url}/api/jobs/{job.id}/status", {"status": "SUBMITTED"})
    assert error.value.code == 400


def test_only_successful_prefill_can_mark_job_filled(dashboard) -> None:
    repository, _profile_path, base_url, _prefill_calls = dashboard
    job = add_job(repository)
    queue_job(repository, job)

    with pytest.raises(HTTPError) as error:
        post_json(
            f"{base_url}/api/jobs/{job.id}/status",
            {"status": "FILLED"},
        )

    assert error.value.code == 400
    assert repository.get(job.id).status == JobStatus.QUEUED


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
    queue_job(repository, filled)
    repository.mark_filled(filled.id)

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
    queue_job(repository, job)
    repository.mark_filled(job.id)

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

            assert repository.get(job.id).status == JobStatus.FILLED
            assert "Status unchanged" in page.locator("#message").inner_text()
        finally:
            browser.close()


def test_prefill_action_uses_profile_and_marks_job_filled(dashboard) -> None:
    repository, profile_path, base_url, prefill_calls = dashboard
    job = add_job(repository)
    queue_job(repository, job)

    with post_json(f"{base_url}/api/jobs/{job.id}/prefill", {}) as response:
        result = json.load(response)

    assert result["job"]["status"] == JobStatus.FILLED.value
    assert repository.get(job.id).status == JobStatus.FILLED
    assert prefill_calls == [(profile_path, str(job.url))]


def test_cancelled_prefill_leaves_job_status_unchanged(dashboard) -> None:
    repository, profile_path, base_url, prefill_calls = dashboard
    job = repository.add(
        JobCreate(
            title="Software Engineer",
            company="Example Company",
            url="https://jobs.example.com/cancel",
            description="Build Python services.",
        )
    )
    queue_job(repository, job)

    with post_json(f"{base_url}/api/jobs/{job.id}/prefill", {}) as response:
        result = json.load(response)

    assert repository.get(job.id).status == JobStatus.QUEUED
    assert result["message"].startswith("Prefill cancelled")
    assert prefill_calls == [(profile_path, str(job.url))]


def test_dashboard_fetch_sources_endpoint_and_queued_sort(tmp_path) -> None:
    from job_copilot.ingestion import FetchAndScoreResult

    repository = JobRepository(tmp_path / "jobs.db")
    profile_path = tmp_path / "profile.json"
    profile_path.write_text("{}", encoding="utf-8")
    sources_path = tmp_path / "sources.json"
    sources_path.write_text('{"greenhouse": [], "lever": []}', encoding="utf-8")

    low = repository.add(
        JobCreate(
            title="Lower Match Role",
            company="Alpha",
            url="https://jobs.example.com/low",
            description="Python role.",
        )
    )
    queue_job(repository, low, score=76)
    high = repository.add(
        JobCreate(
            title="Higher Match Role",
            company="Beta",
            url="https://jobs.example.com/high",
            description="Python role.",
        )
    )
    queue_job(repository, high, score=94)

    def fetch_runner(_sources_path, _profile_path, _repo):
        return FetchAndScoreResult(
            fetched=5,
            added=2,
            duplicates=3,
            queued=1,
            rejected=1,
            board_errors=[],
            scoring_errors=[],
        )

    server = create_dashboard_server(
        repository,
        profile_path,
        port=0,
        sources_path=sources_path,
        fetch_runner=fetch_runner,
    )
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    host, port = server.server_address[:2]
    base_url = f"http://{host}:{port}"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.goto(base_url)
                page.get_by_role("tab", name="Queued").click()
                titles = page.locator("#jobs article h2").all_inner_texts()
                assert titles == ["Higher Match Role", "Lower Match Role"]

                page.get_by_role("button", name="Fetch & Score New Jobs").click()
                page.locator("#fetch-summary").get_by_text("Fetched: 5").wait_for()
                assert "Queued: 1" in page.locator("#fetch-summary").inner_text()
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
