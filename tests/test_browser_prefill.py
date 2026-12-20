from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from job_copilot.browser_prefill import (
    _confirm_live_form,
    _fill_after_confirmation,
    prefill_application_form,
    run_job_prefill,
)
from job_copilot.profile import load_profile


ROOT = Path(__file__).parents[1]
DEMO_FORM = ROOT / "src" / "job_copilot" / "assets" / "application_form.html"
EXAMPLE_PROFILE = ROOT / "profile.example.json"


def test_prefill_local_demo_and_leave_submit_untouched() -> None:
    profile = load_profile(EXAMPLE_PROFILE)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(DEMO_FORM.as_uri())

            report = prefill_application_form(page, profile)

            assert report.filled_fields == (
                "Full name",
                "Email",
                "Phone",
                "Location",
                "GitHub profile",
                "LinkedIn profile",
                "Work authorization",
                "Notice period",
            )
            assert page.get_by_label("Email").input_value() == profile.email
            assert (
                page.get_by_label("Work authorization").input_value()
                == profile.screening_answers.work_authorization
            )
            assert (
                page.get_by_label("Notice period").input_value()
                == profile.screening_answers.notice_period
            )
            assert page.locator("#submission-status").inner_text() == "Not submitted."
            assert page.evaluate("window.applicationSubmitted") is False
        finally:
            browser.close()


def test_missing_labeled_fields_are_reported() -> None:
    profile = load_profile(EXAMPLE_PROFILE)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content("<label for='email'>Email</label><input id='email'>")

            report = prefill_application_form(page, profile)

            assert report.filled_fields == ("Email",)
            assert "Full name" in report.skipped_fields
        finally:
            browser.close()


def test_prefill_supports_placeholders_asterisk_labels_and_radios() -> None:
    base_profile = load_profile(EXAMPLE_PROFILE)
    profile = base_profile.model_copy(
        update={
            "screening_answers": base_profile.screening_answers.model_copy(
                update={"requires_sponsorship": False}
            )
        }
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                """
                <label for="last">Last Name *</label><input id="last">
                <input placeholder="Email address" type="email">
                <fieldset>
                  <legend>Will you require sponsorship?</legend>
                  <label><input type="radio" name="sponsorship" value="Yes"> Yes</label>
                  <label><input type="radio" name="sponsorship" value="No"> No</label>
                </fieldset>
                """
            )

            report = prefill_application_form(page, profile)

            assert page.get_by_label("Last Name *").input_value() == "Name"
            assert page.get_by_placeholder("Email address").input_value() == profile.email
            assert page.get_by_label("No", exact=True).is_checked() is True
            assert "Last name" in report.filled_fields
            assert "Email" in report.filled_fields
            assert "Sponsorship requirement" in report.filled_fields
            assert "Filled (4):" in report.summary() or "Filled (3):" in report.summary()
        finally:
            browser.close()


def test_prefill_supports_india_ctc_and_cover_note() -> None:
    base_profile = load_profile(EXAMPLE_PROFILE)
    profile = base_profile.model_copy(
        update={
            "screening_answers": base_profile.screening_answers.model_copy(
                update={"current_ctc": "12 LPA", "expected_ctc": "18 LPA"}
            )
        }
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                """
                <label for="cctc">Current CTC</label><input id="cctc">
                <label for="ectc">Expected CTC</label><input id="ectc">
                <label for="cover">Cover note</label><textarea id="cover"></textarea>
                """
            )
            report = prefill_application_form(
                page, profile, cover_note="Grounded note."
            )

            assert page.get_by_label("Current CTC").input_value() == "12 LPA"
            assert page.get_by_label("Expected CTC").input_value() == "18 LPA"
            assert page.get_by_label("Cover note").input_value() == "Grounded note."
            assert set(report.filled_fields) == {"Current CTC", "Expected CTC", "Cover note"}
        finally:
            browser.close()


def test_prefill_supports_embedded_iframe_and_custom_answers() -> None:
    base_profile = load_profile(EXAMPLE_PROFILE)
    profile = base_profile.model_copy(
        update={
            "screening_answers": base_profile.screening_answers.model_copy(
                update={"custom_answers": {"Highest qualification": "B.Tech"}}
            )
        }
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                """
                <iframe srcdoc="
                  <label for='email'>Email</label><input id='email' type='email'>
                  <label for='deg'>Highest qualification</label><input id='deg'>
                "></iframe>
                """
            )
            frame = page.frames[1]
            frame.get_by_label("Email").wait_for()

            report = prefill_application_form(page, profile)

            assert frame.get_by_label("Email").input_value() == profile.email
            assert frame.get_by_label("Highest qualification").input_value() == "B.Tech"
            assert "Email" in report.filled_fields
            assert "Highest qualification" in report.filled_fields
        finally:
            browser.close()


def test_prefill_supports_common_name_and_contact_label_variants() -> None:
    profile = load_profile(EXAMPLE_PROFILE)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                """
                <label for="first">First name</label><input id="first">
                <label for="last">Last name</label><input id="last">
                <label for="email">Email address</label><input id="email" type="email">
                <label for="phone">Phone number</label><input id="phone" type="tel">
                <label for="authorization">Work Authorization</label>
                <select id="authorization"><option>Yes</option></select>
                """
            )

            report = prefill_application_form(page, profile)

            assert page.get_by_label("First name").input_value() == "Your"
            assert page.get_by_label("Last name").input_value() == "Name"
            assert page.get_by_label("Email address").input_value() == profile.email
            assert report.filled_fields == (
                "First name",
                "Last name",
                "Email",
                "Phone",
            )
            assert "Work authorization" in report.skipped_fields
        finally:
            browser.close()


def test_prefill_selects_exact_answer_and_attaches_configured_resume(tmp_path) -> None:
    profile = load_profile(EXAMPLE_PROFILE)
    resume_path = tmp_path / "resume.pdf"
    resume_path.write_bytes(b"%PDF-1.4 test")
    profile = profile.model_copy(
        update={
            "resume_pdf_path": resume_path,
            "screening_answers": profile.screening_answers.model_copy(
                update={
                    "work_authorization": "Authorized",
                    "notice_period": "Two weeks",
                }
            ),
        }
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                """
                <form>
                  <label for="authorization">Work authorization</label>
                  <select id="authorization">
                    <option value="">Choose one</option>
                    <option value="authorized">Authorized</option>
                  </select>
                  <label for="notice">Notice period</label>
                  <select id="notice">
                    <option value="two-weeks">Two weeks</option>
                  </select>
                  <label for="resume">Resume</label><input id="resume" type="file">
                  <button type="submit">Submit Application</button>
                </form>
                """
            )
            page.evaluate(
                """() => {
                  window.submitted = false;
                  document.querySelector("form").addEventListener("submit", (event) => {
                    window.submitted = true;
                    event.preventDefault();
                  });
                }"""
            )

            report = prefill_application_form(page, profile)

            assert page.get_by_label("Work authorization").input_value() == "authorized"
            assert page.get_by_label("Notice period").input_value() == "two-weeks"
            assert page.get_by_label("Resume").input_value().endswith("resume.pdf")
            assert "Resume" in report.filled_fields
            assert page.evaluate("window.submitted") is False
        finally:
            browser.close()


def test_prefill_matches_aria_labels_and_exact_aria_combobox_option() -> None:
    profile = load_profile(EXAMPLE_PROFILE)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                """
                <form>
                  <input aria-label="Email" type="email">
                  <input aria-label="Work authorization" role="combobox"
                         aria-controls="authorization-options">
                  <ul id="authorization-options" role="listbox">
                    <li role="option">Replace with your answer</li>
                  </ul>
                </form>
                """
            )

            report = prefill_application_form(page, profile)

            assert page.get_by_label("Email").input_value() == profile.email
            assert page.get_by_label("Work authorization").input_value() == (
                "Replace with your answer"
            )
            assert "Email" in report.filled_fields
            assert "Work authorization" in report.filled_fields
        finally:
            browser.close()


def test_ambiguous_label_is_reported_without_aborting_other_fields() -> None:
    profile = load_profile(EXAMPLE_PROFILE)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                """
                <label for="email-one">Email</label><input id="email-one">
                <label for="email-two">Email</label><input id="email-two">
                <label for="phone">Phone</label><input id="phone">
                """
            )

            report = prefill_application_form(page, profile)

            assert "Email" in report.skipped_fields
            assert any("matches 2 controls" in detail for detail in report.details)
            assert page.get_by_label("Phone").input_value() == profile.phone
            assert "Phone" in report.filled_fields
        finally:
            browser.close()


def test_cancel_before_confirmation_does_not_fill_profile_data() -> None:
    profile = load_profile(EXAMPLE_PROFILE)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                '<label for="email">Email</label><input id="email">'
            )

            result = _fill_after_confirmation(
                page.context,
                profile,
                lambda _context: None,
            )

            assert result is None
            assert page.get_by_label("Email").input_value() == ""
        finally:
            browser.close()


@pytest.mark.parametrize(
    ("confirmation", "should_continue"),
    [("FILL", True), ("fill", False), ("", False)],
)
def test_live_prefill_requires_explicit_confirmation(
    monkeypatch,
    confirmation: str,
    should_continue: bool,
) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            responses = iter(("", "1", confirmation))
            monkeypatch.setattr("builtins.input", lambda _prompt: next(responses))

            selected_page = _confirm_live_form(page.context)

            assert (selected_page is page) is should_continue
        finally:
            browser.close()


def test_job_prefill_rejects_non_http_job_urls() -> None:
    profile = load_profile(EXAMPLE_PROFILE)

    with pytest.raises(ValueError, match="HTTP or HTTPS"):
        run_job_prefill(
            profile,
            "file:///C:/sensitive.html",
        )
