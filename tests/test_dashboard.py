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


def test_dashboard_formats_html_job_descriptions(dashboard) -> None:
    repository, _profile_path, base_url, _prefill_calls = dashboard
    job = repository.add(
        JobCreate(
            title="Software Engineer",
            company="Example Company",
            url="https://jobs.example.com/html-description",
            description="<div><p>Build services.</p><ul><li>Own projects</li></ul></div>",
        )
    )

    with urlopen(f"{base_url}/api/jobs") as response:
        result = json.load(response)

    listed_job = next(item for item in result["jobs"] if item["id"] == job.id)
    assert listed_job["job_description"] == "Build services.\n\n- Own projects"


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
            page.goto(f"{base_url}/jobs")
            note = page.get_by_text(
                "Preference notes: Work mode 'On-site' is not preferred."
            )
            note.wait_for()
            assert note.is_visible()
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
            page.goto(f"{base_url}/jobs")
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
            page.goto(f"{base_url}/jobs")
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
                page.goto(f"{base_url}/jobs")
                page.get_by_text("Higher Match Role", exact=True).wait_for()
                page.get_by_role("tab", name="Queued").click()
                titles = page.locator("#jobs article h2").all_inner_texts()
                assert titles == ["Higher Match Role", "Lower Match Role"]

                page.get_by_role("button", name="Fetch & Score New Jobs").click()
                page.locator("#fetch-summary").get_by_text("Fetched: 5").wait_for()
                assert "Queued: 1" in page.locator("#fetch-summary").inner_text()

                page.get_by_role("link", name="Profile & Resume").click()
                page.get_by_role("button", name="Hyderabad").click()
                page.locator("#preferences-form input[name='full_name']").fill("Aarav Sharma")
                page.locator("#preferences-form input[name='email']").fill("aarav@example.in")
                page.locator("#preferences-form input[name='phone']").fill("+91 98765 43210")
                page.get_by_role("button", name="Save Preferences & Fetch India Jobs").click()
                page.locator("#fetch-summary").get_by_text("Fetched: 5").wait_for()
                assert json.loads(profile_path.read_text(encoding="utf-8"))["full_name"] == "Aarav Sharma"

                page.get_by_label("Search jobs").fill("Higher Match")
                page.get_by_text("Lower Match Role", exact=True).wait_for(state="detached")
                assert page.get_by_text("Higher Match Role", exact=True).is_visible()

                page.get_by_label("Choose color theme").select_option("india")
                assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "india"
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_retry_failed_ollama_status_and_prefill_session_endpoints(tmp_path) -> None:
    from pathlib import Path
    from job_copilot.browser_prefill import PrefillSessionManager

    repository = JobRepository(tmp_path / "jobs.db")
    profile_path = tmp_path / "profile.json"
    profile_path.write_text(
        (Path(__file__).parents[1] / "profile.example.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    failed_job = repository.add(
        JobCreate(
            title="Failed Role",
            company="Acme",
            url="https://jobs.example.com/fail",
            description="Python role.",
        )
    )
    repository.update_status(failed_job.id, JobStatus.FAILED)

    manager = PrefillSessionManager(headless=True)
    server = create_dashboard_server(
        repository,
        profile_path,
        port=0,
        session_manager=manager,
    )
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    host, port = server.server_address[:2]
    base_url = f"http://{host}:{port}"
    try:
        with urlopen(f"{base_url}/api/ollama/status") as response:
            ollama = json.load(response)
        assert "online" in ollama

        with post_json(f"{base_url}/api/jobs/retry-failed", {}) as response:
            retried = json.load(response)
        assert retried["retried"] == 1
        assert repository.get(failed_job.id).status == JobStatus.DISCOVERED

        with post_json(
            f"{base_url}/api/settings",
            {"ollama_model": "llama3.2", "minimum_fit_score": 82},
        ) as response:
            updated_settings = json.load(response)
        assert updated_settings == {"ollama_model": "llama3.2", "minimum_fit_score": 82}

        with pytest.raises(HTTPError) as bad_settings:
            post_json(
                f"{base_url}/api/settings",
                {"ollama_model": "llama3.2", "minimum_fit_score": 150},
            )
        assert bad_settings.value.code == 400
    finally:
        manager.close_all()
        server.shutdown()
        server.server_close()
        thread.join()


def test_extension_api_health_lookup_status_and_cors(dashboard) -> None:
    repository, _profile_path, base_url, _prefill_calls = dashboard
    job = add_job(repository)

    req_health = Request(
        f"{base_url}/api/health",
        headers={"Origin": "chrome-extension://abcdefghijklmnop"},
    )
    with urlopen(req_health) as response:
        assert response.headers.get("Access-Control-Allow-Origin") == "chrome-extension://abcdefghijklmnop"
        assert json.load(response)["status"] == "ok"

    req_evil = Request(
        f"{base_url}/api/health",
        headers={"Origin": "https://evil.example.com"},
    )
    with urlopen(req_evil) as response:
        assert response.headers.get("Access-Control-Allow-Origin") is None

    with urlopen(
        f"{base_url}/api/jobs/lookup?url={quote(str(job.job_url) + '?utm_source=test', safe='')}"
    ) as response:
        found = json.load(response)
    assert found["found"] is True
    assert found["job"]["id"] == job.id

    with post_json(
        f"{base_url}/api/jobs/status",
        {"url": "https://jobs.example.com/visited", "title": "Visited Role", "status": "DISCOVERED"},
    ) as response:
        created = json.load(response)
    assert created["created"] is True
    assert created["job"]["status"] == "DISCOVERED"

    with post_json(
        f"{base_url}/api/jobs/status",
        {"job_id": job.id, "status": "FILLED", "extension_prefilled": True},
    ) as response:
        filled = json.load(response)
    assert filled["job"]["status"] == "FILLED"


def test_extension_mv3_manifest_and_csp_hygiene() -> None:
    from pathlib import Path

    ext_dir = Path(__file__).parents[1] / "extension"
    manifest = json.loads((ext_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["manifest_version"] == 3
    assert manifest["permissions"] == ["activeTab", "storage"]
    assert manifest["host_permissions"] == ["http://127.0.0.1:*/*"]
    assert (ext_dir / manifest["background"]["service_worker"]).is_file()
    assert (ext_dir / manifest["action"]["default_popup"]).is_file()
    popup_html = (ext_dir / "popup.html").read_text(encoding="utf-8")
    assert '<script src="popup.js"></script>' in popup_html
    assert "<script>" not in popup_html


def test_extension_zip_download_and_resume_upload(dashboard, monkeypatch) -> None:
    import base64
    import io
    import zipfile
    from pathlib import Path

    _repository, profile_path, base_url, _prefill_calls = dashboard

    for route in ("/", "/jobs", "/applications", "/sources", "/profile", "/extension", "/settings"):
        with urlopen(f"{base_url}{route}") as route_page:
            assert route_page.status == 200

    with urlopen(f"{base_url}/api/extension/download") as response:
        assert response.headers.get("Content-Type") == "application/zip"
        zip_bytes = response.read()

    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        names = set(zf.namelist())
    assert "job-copilot-extension/manifest.json" in names
    assert "job-copilot-extension/popup.js" in names
    assert "job-copilot-extension/content.js" in names

    monkeypatch.setattr(
        "job_copilot.dashboard.extract_resume_text",
        lambda path: "Python FastAPI Bengaluru 3 years experience",
    )
    fake_pdf = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
    with post_json(
        f"{base_url}/api/profile/resume-upload",
        {
            "filename": "my resume.pdf",
            "content_base64": base64.b64encode(fake_pdf).decode("ascii"),
        },
    ) as response:
        uploaded = json.load(response)

    assert uploaded["ok"] is True
    assert uploaded["resume_pdf_path"] == "my_resume.pdf"
    assert (Path(profile_path).parent / "my_resume.pdf").is_file()
    assert uploaded["char_count"] > 10


def test_extension_content_script_prefills_spa_and_shadow_forms() -> None:
    from pathlib import Path

    ext_dir = Path(__file__).parents[1] / "extension"
    content_js = (ext_dir / "content.js").read_text(encoding="utf-8")
    profile = json.loads((Path(__file__).parents[1] / "profile.example.json").read_text(encoding="utf-8"))
    profile["full_name"] = "Aarav Sharma"
    profile["screening_answers"]["requires_sponsorship"] = False

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                """
                <form id="app-form">
                  <input name="first_name" placeholder="First Name">
                  <input name="last_name" placeholder="Last Name">
                  <input name="email_address" type="email">
                  <input name="phone_number" type="tel">
                  <select name="notice_period">
                    <option value="">Select</option>
                    <option value="Replace with your answer">Replace with your answer</option>
                  </select>
                  <fieldset>
                    <legend>Will you require sponsorship?</legend>
                    <label><input type="radio" name="sponsorship" value="Yes"> Yes</label>
                    <label><input type="radio" name="sponsorship" value="No"> No</label>
                  </fieldset>
                  <div id="shadow-host"></div>
                </form>
                <script>
                  const host = document.getElementById("shadow-host");
                  const shadow = host.attachShadow({ mode: "open" });
                  shadow.innerHTML = '<label for="gh">GitHub</label><input id="gh">';
                </script>
                """
            )
            result = page.evaluate(
                """({ code, profile }) => {
                  let captured = null;
                  window.chrome = {
                    runtime: {
                      onMessage: {
                        addListener(fn) { captured = fn; }
                      }
                    }
                  };
                  eval(code);
                  let response = null;
                  captured({ type: "PREFILL_FORM", profile, coverNote: "" }, {}, (res) => { response = res; });
                  return response;
                }""",
                {"code": content_js, "profile": profile},
            )

            assert result["ok"] is True
            assert page.locator("input[name='first_name']").input_value() == "Aarav"
            assert page.locator("input[name='last_name']").input_value() == "Sharma"
            assert page.locator("input[name='email_address']").input_value() == profile["email"]
            assert page.locator("input[name='phone_number']").input_value() == profile["phone"]
            assert page.locator("select[name='notice_period']").input_value() == "Replace with your answer"
            assert page.get_by_label("No", exact=True).is_checked() is True
            assert page.locator("#shadow-host input").input_value() == profile["github_url"]
        finally:
            browser.close()


def test_extension_learn_endpoint_and_capture_form_answers(tmp_path) -> None:
    from pathlib import Path

    ext_dir = Path(__file__).parents[1] / "extension"
    content_js = (ext_dir / "content.js").read_text(encoding="utf-8")
    profile_data = json.loads(
        (Path(__file__).parents[1] / "profile.example.json").read_text(encoding="utf-8")
    )
    profile_data["full_name"] = "Aarav Sharma"

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                """
                <form>
                  <label for="email">Email</label>
                  <input id="email" type="email" value="you@example.com">
                  <label for="phone">Phone</label>
                  <input id="phone" type="tel" value="+91 99999 88888">
                  <label for="qual">Highest qualification *</label>
                  <input id="qual" value="B.Tech CS">
                </form>
                """
            )
            captured = page.evaluate(
                """({ code, profile }) => {
                  let listener = null;
                  window.chrome = { runtime: { onMessage: { addListener(fn) { listener = fn; } } } };
                  eval(code);
                  let response = null;
                  listener({ type: "CAPTURE_FORM_ANSWERS", profile }, {}, (res) => { response = res; });
                  return response;
                }""",
                {"code": content_js, "profile": profile_data},
            )
        finally:
            browser.close()

    assert captured["ok"] is True
    by_q = {item["question"]: item for item in captured["candidates"]}
    assert "Email" not in by_q
    assert by_q["Phone"]["is_update"] is True
    assert by_q["Phone"]["field_key"] == "Phone"
    assert by_q["Phone"]["answer"] == "+91 99999 88888"
    assert by_q["Highest qualification"]["is_update"] is False
    assert by_q["Highest qualification"]["field_key"] is None
    assert by_q["Highest qualification"]["answer"] == "B.Tech CS"

    repository = JobRepository(tmp_path / "jobs.db")
    profile_path = tmp_path / "profile.json"
    profile_path.write_text(json.dumps(profile_data), encoding="utf-8")
    server = create_dashboard_server(repository, profile_path, port=0)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    host, port = server.server_address[:2]
    base_url = f"http://{host}:{port}"
    try:
        with post_json(
            f"{base_url}/api/profile/learn",
            {
                "updates": [
                    {"field_key": "Phone", "question": "Phone", "answer": "+91 99999 88888"},
                    {"field_key": None, "question": "Highest qualification", "answer": "B.Tech CS"},
                ]
            },
        ) as response:
            learned = json.load(response)

        assert learned["ok"] is True
        assert learned["learned_count"] == 2
        saved = json.loads(profile_path.read_text(encoding="utf-8"))
        assert saved["phone"] == "+91 99999 88888"
        assert saved["screening_answers"]["custom_answers"]["Highest qualification"] == "B.Tech CS"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_security_headers_host_validation_pagination_and_async_tasks(
    dashboard,
) -> None:
    import time
    from pathlib import Path

    repository, profile_path, base_url, _prefill_calls = dashboard
    profile_path.write_text(
        (Path(__file__).parents[1] / "profile.example.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    with post_json(f"{base_url}/api/jobs/score-discovered?async=1", {}) as response:
        assert response.status == 202
        queued_task = json.load(response)
    task_id = queued_task["task_id"]

    deadline = time.monotonic() + 5
    final_task = None
    while time.monotonic() < deadline:
        with urlopen(f"{base_url}/api/tasks/{task_id}") as response:
            final_task = json.load(response)
        if final_task["status"] in {"completed", "failed"}:
            break
        time.sleep(0.05)
    assert final_task is not None
    assert final_task["status"] == "completed"
    assert final_task["result"]["scored"] == 0

    for idx in range(3):
        repository.add(
            JobCreate(
                title=f"Engineer {idx}",
                company="Acme",
                url=f"https://jobs.example.com/eng-{idx}",
                description="Python role.",
            )
        )

    with urlopen(f"{base_url}/api/jobs?limit=2&offset=1") as response:
        assert response.headers.get("X-Content-Type-Options") == "nosniff"
        assert response.headers.get("X-Frame-Options") == "DENY"
        assert response.headers.get("X-Request-ID")
        page_data = json.load(response)
    assert page_data["total"] == 3
    assert len(page_data["jobs"]) == 2
    assert page_data["limit"] == 2
    assert page_data["offset"] == 1

    evil_host_req = Request(
        f"{base_url}/api/health",
        headers={"Host": "evil.attacker.com"},
    )
    with pytest.raises(HTTPError) as forbidden:
        urlopen(evil_host_req)
    assert forbidden.value.code == 403
