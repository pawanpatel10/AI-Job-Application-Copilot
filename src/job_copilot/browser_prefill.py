"""Safely fill the local application-form demo without submitting it."""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from playwright.sync_api import Error, Page, sync_playwright
from pydantic import ValidationError

from job_copilot.profile import Profile, load_profile


@dataclass(frozen=True)
class PrefillReport:
    filled_fields: tuple[str, ...]
    skipped_fields: tuple[str, ...]


def prefill_application_form(page: Page, profile: Profile) -> PrefillReport:
    """Fill matching labeled fields; never click buttons or submit the form."""

    fields = (
        ("Full name", profile.full_name),
        ("Email", profile.email),
        ("Phone", profile.phone),
        ("Location", profile.location),
        ("GitHub profile", str(profile.github_url)),
        ("LinkedIn profile", str(profile.linkedin_url)),
        ("Work authorization", profile.screening_answers.work_authorization),
        ("Notice period", profile.screening_answers.notice_period),
    )
    filled: list[str] = []
    skipped: list[str] = []

    for label, value in fields:
        locator = page.get_by_label(label, exact=True)
        count = locator.count()
        if count == 0:
            skipped.append(label)
            continue
        if count != 1:
            raise ValueError(f"Expected one field labeled '{label}', found {count}.")
        locator.fill(value)
        filled.append(label)

    return PrefillReport(tuple(filled), tuple(skipped))


def run_prefill_demo(
    profile: Profile,
    review: Callable[[Page, PrefillReport], None],
) -> PrefillReport:
    """Open the local demo, prefill it, and keep it open during review."""

    demo_form = _demo_form_path()
    if not demo_form.is_file():
        raise FileNotFoundError(f"Local demo form was not found: {demo_form}")

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False)
        try:
            page = browser.new_page()
            page.goto(demo_form.as_uri())
            report = prefill_application_form(page, profile)
            review(page, report)
            return report
        finally:
            browser.close()


def _demo_form_path() -> Path:
    return Path(__file__).resolve().parents[2] / "demo" / "application_form.html"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Open the local demo form and prefill it from your profile."
    )
    parser.add_argument("--profile", default="profile.json")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        profile = load_profile(Path(args.profile))
        run_prefill_demo(profile, _review_in_terminal)
    except (OSError, ValueError, ValidationError, Error) as error:
        print(f"Browser prefill failed: {error}", file=sys.stderr)
        return 1
    return 0


def _review_in_terminal(page: Page, report: PrefillReport) -> None:
    del page
    print(f"Filled fields: {', '.join(report.filled_fields)}")
    if report.skipped_fields:
        print(f"Skipped fields: {', '.join(report.skipped_fields)}")
    input("Review the visible local form. Press Enter to close the browser.")


if __name__ == "__main__":
    raise SystemExit(main())
