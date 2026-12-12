from pathlib import Path

from playwright.sync_api import sync_playwright

from job_copilot.browser_prefill import prefill_application_form
from job_copilot.profile import load_profile


ROOT = Path(__file__).parents[1]
DEMO_FORM = ROOT / "demo" / "application_form.html"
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
