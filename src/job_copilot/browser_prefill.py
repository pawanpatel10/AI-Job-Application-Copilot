"""Safely fill the local application-form demo without submitting it."""

from __future__ import annotations

import argparse
import queue
import sys
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from playwright.sync_api import BrowserContext, Error, Frame, Locator, Page, sync_playwright
from pydantic import ValidationError

from job_copilot.profile import Profile, load_profile


@dataclass(frozen=True)
class PrefillReport:
    filled_fields: tuple[str, ...]
    skipped_fields: tuple[str, ...]
    details: tuple[str, ...] = ()

    def summary(self) -> str:
        filled = ", ".join(self.filled_fields) or "none"
        skipped = ", ".join(self.skipped_fields) or "none"
        return (
            f"Filled ({len(self.filled_fields)}): {filled} | "
            f"Skipped ({len(self.skipped_fields)}): {skipped}"
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "filled_fields": list(self.filled_fields),
            "skipped_fields": list(self.skipped_fields),
            "details": list(self.details),
            "summary": self.summary(),
        }


def prefill_application_form(
    page: Page,
    profile: Profile,
    *,
    cover_note: str | None = None,
) -> PrefillReport:
    """Fill supported labeled fields without submitting the form."""

    first_name, separator, last_name = profile.full_name.partition(" ")
    fields = (
        ("Full name", ("Full name", "Full Name", "Name"), profile.full_name),
        ("First name", ("First name", "First Name"), first_name),
        ("Last name", ("Last name", "Last Name"), last_name if separator else ""),
        ("Email", ("Email", "Email address", "Email Address"), profile.email),
        ("Phone", ("Phone", "Phone number", "Phone Number", "Mobile"), profile.phone),
        ("Location", ("Location", "City", "Current location", "Current Location"), profile.location),
        ("GitHub profile", ("GitHub profile", "GitHub", "GitHub URL"), str(profile.github_url)),
        ("LinkedIn profile", ("LinkedIn profile", "LinkedIn", "LinkedIn URL"), str(profile.linkedin_url)),
        (
            "Portfolio",
            ("Portfolio", "Portfolio URL", "Personal website", "Website"),
            str(profile.portfolio_url or ""),
        ),
        (
            "Work authorization",
            ("Work authorization", "Work Authorization", "Are you legally authorized to work?"),
            profile.screening_answers.work_authorization,
        ),
        (
            "Notice period",
            ("Notice period", "Notice Period"),
            profile.screening_answers.notice_period,
        ),
        (
            "Years of experience",
            ("Years of experience", "Years Experience", "Total years of experience"),
            profile.screening_answers.years_experience or "",
        ),
        (
            "Experience summary",
            ("Experience summary", "Relevant experience", "Summary", "Additional information"),
            profile.experience_summary or "",
        ),
        (
            "Sponsorship requirement",
            ("Sponsorship requirement", "Will you require sponsorship?", "Visa sponsorship"),
            (
                ""
                if profile.screening_answers.requires_sponsorship is None
                else (
                    "Yes"
                    if profile.screening_answers.requires_sponsorship
                    else "No"
                )
            ),
        ),
        (
            "Core stack",
            ("Core stack", "Technologies", "Technical skills"),
            ", ".join(profile.screening_answers.core_stack),
        ),
        (
            "Current CTC",
            ("Current CTC", "Current salary", "Current compensation"),
            profile.screening_answers.current_ctc or "",
        ),
        (
            "Expected CTC",
            ("Expected CTC", "Expected salary", "Desired salary", "Expected compensation"),
            profile.screening_answers.expected_ctc or "",
        ),
        (
            "Cover note",
            ("Cover letter", "Cover Letter", "Cover note", "Why do you want to work here?"),
            (cover_note or "").strip(),
        ),
        *(
            (question.strip(), (question.strip(),), answer.strip())
            for question, answer in profile.screening_answers.custom_answers.items()
            if question.strip() and answer.strip()
        ),
    )
    filled: list[str] = []
    skipped: list[str] = []
    details: list[str] = []

    for report_label, labels, value in fields:
        if value and _try_fill_radio_group(page, labels, value):
            filled.append(report_label)
            continue
        found = _find_labeled_control(
            page,
            labels,
            report_label,
            skipped,
            details,
        )
        if found is None:
            continue
        scope, locator = found
        if not value:
            skipped.append(report_label)
            continue

        tag_name = locator.evaluate("(element) => element.tagName.toLowerCase()")
        input_type = locator.get_attribute("type") or "text"
        if not locator.is_visible() or not locator.is_editable():
            skipped.append(report_label)
            details.append(f"{report_label}: field is hidden or not editable.")
            continue

        if tag_name == "select":
            matching_options = locator.locator("option").evaluate_all(
                """(options, answer) => options.filter((option) =>
                  option.value.trim().toLowerCase() === answer.trim().toLowerCase()
                  || option.label.trim().toLowerCase() === answer.trim().toLowerCase()
                ).map((option) => option.value)""",
                value,
            )
            if len(matching_options) != 1:
                skipped.append(report_label)
                details.append(
                    f"{report_label}: no unique dropdown option exactly matches the saved answer."
                )
                continue
            locator.select_option(value=matching_options[0])
            filled.append(report_label)
        elif locator.get_attribute("role") == "combobox":
            if tag_name != "input":
                skipped.append(report_label)
                details.append(
                    f"{report_label}: custom combobox is not a supported text input."
                )
                continue
            locator.fill(value)
            options = scope.get_by_role("option", name=value, exact=True)
            if options.count() != 1 or not options.is_visible():
                locator.fill("")
                skipped.append(report_label)
                details.append(
                    f"{report_label}: no unique visible combobox option exactly matches the saved answer."
                )
                continue
            options.click()
            filled.append(report_label)
        elif tag_name == "textarea" or (
            tag_name == "input"
            and input_type in {"text", "email", "tel", "url", "search"}
        ):
            locator.fill(value)
            filled.append(report_label)
        else:
            skipped.append(report_label)
            details.append(
                f"{report_label}: unsupported control type '{input_type}'."
            )

    _attach_resume(page, profile, filled, skipped, details)

    return PrefillReport(tuple(filled), tuple(skipped), tuple(details))


def _candidate_scopes(page: Page) -> list[Page | Frame]:
    scopes: list[Page | Frame] = [page]
    for frame in page.frames:
        if frame is not page.main_frame and not frame.is_detached():
            scopes.append(frame)
    return scopes


def _try_fill_radio_group(
    page: Page,
    labels: tuple[str, ...],
    value: str,
) -> bool:
    for scope in _candidate_scopes(page):
        for role in ("radiogroup", "group"):
            for label in labels:
                group = scope.get_by_role(role, name=label, exact=True)
                if group.count() != 1:
                    group = scope.get_by_role(role, name=label, exact=False)
                if group.count() != 1:
                    continue
                option = group.get_by_label(value, exact=True)
                if option.count() != 1:
                    option = group.get_by_label(value, exact=False)
                if option.count() == 1:
                    input_type = option.get_attribute("type") or ""
                    if input_type == "radio" and option.is_visible() and option.is_enabled():
                        option.check()
                        return True
    return False


def _find_labeled_control(
    page: Page,
    labels: tuple[str, ...],
    report_label: str,
    skipped: list[str],
    details: list[str],
) -> tuple[Page | Frame, Locator] | None:
    for scope in _candidate_scopes(page):
        for label in labels:
            candidate = scope.get_by_label(label, exact=True)
            count = candidate.count()
            if count > 1:
                skipped.append(report_label)
                details.append(
                    f"{report_label}: accessible label '{label}' matches {count} controls."
                )
                return None
            if count == 1:
                return scope, candidate

        for label in labels:
            # Avoid matching generic short aliases like "Name" against "Last Name *".
            if label.casefold() == "name":
                continue
            candidate = scope.get_by_label(label, exact=False)
            if candidate.count() == 1:
                return scope, candidate

        for exact in (True, False):
            for label in labels:
                if not exact and label.casefold() == "name":
                    continue
                candidate = scope.get_by_placeholder(label, exact=exact)
                if candidate.count() == 1:
                    return scope, candidate

    skipped.append(report_label)
    return None


def _attach_resume(
    page: Page,
    profile: Profile,
    filled: list[str],
    skipped: list[str],
    details: list[str],
) -> None:
    labels = ("Resume", "Resume/CV", "Resume / CV", "CV", "Upload resume", "Attach Resume")
    found = _find_labeled_control(
        page,
        labels,
        "Resume",
        skipped,
        details,
    )

    if found is None:
        return
    _scope, locator = found
    if profile.resume_pdf_path is None:
        skipped.append("Resume")
        details.append("Resume: no resume_pdf_path is configured in the profile.")
        return

    resume_path = profile.resume_pdf_path.expanduser().resolve()
    if resume_path.suffix.casefold() != ".pdf" or not resume_path.is_file():
        skipped.append("Resume")
        details.append(f"Resume: configured PDF was not found or is not a PDF: {resume_path}")
        return
    if (
        locator.get_attribute("type") != "file"
        or not locator.is_editable()
    ):
        skipped.append("Resume")
        details.append("Resume: labeled control is not an editable file input.")
        return

    locator.set_input_files(resume_path)
    filled.append("Resume")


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


def _fill_after_confirmation(
    context: BrowserContext,
    profile: Profile,
    confirm: Callable[[BrowserContext], Page | None],
) -> tuple[Page, PrefillReport] | None:
    page = confirm(context)
    if page is None:
        return None

    report = prefill_application_form(page, profile)
    if not report.filled_fields:
        skipped = ", ".join(report.skipped_fields) or "none identified"
        raise ValueError(
            "No supported fields were filled. "
            f"Skipped fields: {skipped}. Review and complete the form manually."
        )
    return page, report


def run_job_prefill(
    profile: Profile,
    job_url: str,
) -> PrefillReport | None:
    """Open a selected job page and fill a form only after explicit confirmation."""

    parsed_url = urlsplit(job_url)
    if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
        raise ValueError("The job URL must be an HTTP or HTTPS address.")

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False)
        try:
            context = browser.new_context()
            page = context.new_page()
            page.goto(job_url, wait_until="domcontentloaded")
            confirmed = _fill_after_confirmation(
                context,
                profile,
                _confirm_live_form,
            )
            if confirmed is None:
                return None

            form_page, report = confirmed
            _review_live_form(form_page, report)
            return report
        finally:
            browser.close()


class _PrefillSession:
    """Owns a visible Playwright browser on its own thread for UI-driven confirmation."""

    def __init__(self, job_id: int, job_url: str, *, headless: bool = False) -> None:
        parsed_url = urlsplit(job_url)
        if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
            raise ValueError("The job URL must be an HTTP or HTTPS address.")
        self.job_id = job_id
        self.job_url = job_url
        self._headless = headless
        self._commands: queue.Queue[tuple[str, dict[str, Any], queue.Queue[tuple[bool, Any]]]] = queue.Queue()
        self._ready: queue.Queue[tuple[bool, Any]] = queue.Queue()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        ok, payload = self._ready.get(timeout=30)
        if not ok:
            raise payload

    def _run(self) -> None:
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=self._headless)
                try:
                    context = browser.new_context()
                    page = context.new_page()
                    page.goto(self.job_url, wait_until="domcontentloaded")
                    self._ready.put((True, self._snapshot_tabs(context)))
                    while True:
                        cmd, kwargs, reply = self._commands.get()
                        try:
                            if cmd == "list_tabs":
                                reply.put((True, self._snapshot_tabs(context)))
                            elif cmd == "fill":
                                pages = context.pages
                                idx = kwargs["tab_index"]
                                if not 0 <= idx < len(pages):
                                    raise ValueError("Selected browser tab is no longer open.")
                                target = pages[idx]
                                report = prefill_application_form(
                                    target,
                                    kwargs["profile"],
                                    cover_note=kwargs.get("cover_note"),
                                )
                                if not report.filled_fields:
                                    skipped = ", ".join(report.skipped_fields) or "none identified"
                                    raise ValueError(
                                        "No supported fields were filled. "
                                        f"Skipped fields: {skipped}. Review and complete the form manually."
                                    )
                                reply.put((True, report))
                            elif cmd == "close":
                                reply.put((True, None))
                                break
                        except Exception as error:
                            reply.put((False, error))
                finally:
                    browser.close()
        except Exception as error:
            if self._ready.empty():
                self._ready.put((False, error))

    @staticmethod
    def _snapshot_tabs(context: BrowserContext) -> list[dict[str, object]]:
        tabs: list[dict[str, object]] = []
        for index, page in enumerate(context.pages):
            try:
                title = page.title()
            except Error:
                title = ""
            tabs.append({"index": index, "url": page.url, "title": title})
        return tabs

    def _call(self, cmd: str, **kwargs: Any) -> Any:
        reply: queue.Queue[tuple[bool, Any]] = queue.Queue()
        self._commands.put((cmd, kwargs, reply))
        ok, payload = reply.get(timeout=60)
        if not ok:
            raise payload
        return payload

    def list_tabs(self) -> list[dict[str, object]]:
        return self._call("list_tabs")

    def fill(
        self,
        tab_index: int,
        profile: Profile,
        *,
        cover_note: str | None = None,
    ) -> PrefillReport:
        return self._call(
            "fill",
            tab_index=tab_index,
            profile=profile,
            cover_note=cover_note,
        )

    def close(self) -> None:
        if self._thread.is_alive():
            try:
                self._call("close")
            except (queue.Empty, Error):
                pass
            self._thread.join(timeout=5)


class PrefillSessionManager:
    """Manage active visible-browser prefill sessions for the local dashboard."""

    def __init__(self, *, headless: bool = False) -> None:
        self._headless = headless
        self._lock = threading.Lock()
        self._sessions: dict[str, _PrefillSession] = {}

    def start(self, job_id: int, job_url: str) -> tuple[str, list[dict[str, object]]]:
        session = _PrefillSession(job_id, job_url, headless=self._headless)
        session_id = uuid.uuid4().hex
        with self._lock:
            self._sessions[session_id] = session
        return session_id, session.list_tabs()

    def _get(self, session_id: str) -> _PrefillSession:
        with self._lock:
            session = self._sessions.get(session_id)
        if session is None:
            raise KeyError(f"Prefill session not found: {session_id}")
        return session

    def list_tabs(self, session_id: str) -> list[dict[str, object]]:
        return self._get(session_id).list_tabs()

    def job_id_for(self, session_id: str) -> int:
        return self._get(session_id).job_id

    def fill(
        self,
        session_id: str,
        tab_index: int,
        profile: Profile,
        *,
        cover_note: str | None = None,
    ) -> tuple[int, PrefillReport]:
        session = self._get(session_id)
        report = session.fill(tab_index, profile, cover_note=cover_note)
        return session.job_id, report

    def close(self, session_id: str) -> None:
        with self._lock:
            session = self._sessions.pop(session_id, None)
        if session is not None:
            session.close()

    def close_all(self) -> None:
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for session in sessions:
            session.close()


def _demo_form_path() -> Path:
    return Path(__file__).resolve().parent / "assets" / "application_form.html"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Prefill the local demo or a selected job application form."
    )
    parser.add_argument("--profile", default="profile.json")
    parser.add_argument(
        "--job-url",
        help="Open a selected job listing, then confirm the application form before prefilling.",
    )
    return parser


def _confirm_live_form(context: BrowserContext) -> Page | None:
    print(
        "Use the visible browser to open the employer's application form. "
        "Complete any security checks yourself; this tool will not bypass them."
    )
    if (
        input("Press Enter when the form is ready, or type C to cancel: ")
        .strip()
        .casefold()
        == "c"
    ):
        return None

    pages = context.pages
    for index, page in enumerate(pages, start=1):
        print(f"{index}: {page.url}")

    selection = input("Choose the form tab number (or C to cancel): ").strip()
    if selection.casefold() == "c":
        return None
    try:
        selected_number = int(selection)
        if not 1 <= selected_number <= len(pages):
            raise ValueError
        selected_index = selected_number - 1
        page = pages[selected_index]
    except (ValueError, IndexError) as error:
        raise ValueError("Select a valid open browser tab number.") from error

    print(f"Selected form: {page.url}")
    if input(
        "Type FILL to put your profile data into this page, or anything else to cancel: "
    ).strip() != "FILL":
        return None
    return page


def _review_live_form(page: Page, report: PrefillReport) -> None:
    del page
    print(f"Profile fields filled: {', '.join(report.filled_fields) or 'none'}")
    if report.skipped_fields:
        print(f"Skipped or unsupported fields: {', '.join(report.skipped_fields)}")
    for detail in report.details:
        print(f"  - {detail}")
    input(
        "Review the form and handle any checks yourself. "
        "Submit manually if ready, then press Enter to close the browser."
    )


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        profile = load_profile(Path(args.profile))
        if args.job_url:
            report = run_job_prefill(profile, args.job_url)
            if report is None:
                print("Prefill cancelled; no profile data was entered.")
                return 0
        else:
            run_prefill_demo(profile, _review_in_terminal)
    except (EOFError, OSError, ValueError, ValidationError, Error) as error:
        print(f"Browser prefill failed: {error}", file=sys.stderr)
        return 1
    return 0


def _review_in_terminal(page: Page, report: PrefillReport) -> None:
    del page
    print(f"Filled fields: {', '.join(report.filled_fields) or 'none'}")
    if report.skipped_fields:
        print(f"Skipped fields: {', '.join(report.skipped_fields)}")
    for detail in report.details:
        print(f"  - {detail}")
    input("Review the visible local form. Press Enter to close the browser.")


if __name__ == "__main__":
    raise SystemExit(main())
