"""Visible Playwright autofill workflow with a human-controlled finish."""

from __future__ import annotations

from job_copilot.browser_prefill import (
    PrefillReport,
    prefill_application_form,
    run_job_prefill,
)
from job_copilot.profile import Profile


def run_autofill(profile: Profile, job_url: str) -> PrefillReport | None:
    """Open a listing and prefill only after the user confirms the form page."""

    return run_job_prefill(profile, job_url)


__all__ = ["PrefillReport", "prefill_application_form", "run_autofill"]
