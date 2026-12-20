"""Profile data model and JSON loader."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PdfReadError
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, HttpUrl, ValidationError


class ScreeningAnswers(BaseModel):
    """Answers that can be reused for common application questions."""

    model_config = ConfigDict(extra="forbid")

    work_authorization: str = Field(min_length=1)
    notice_period: str = Field(min_length=1)
    years_experience: str | None = None
    requires_sponsorship: bool | None = None
    current_ctc: str | None = None
    expected_ctc: str | None = None
    core_stack: list[str] = Field(default_factory=list)
    custom_answers: dict[str, str] = Field(default_factory=dict)


class Profile(BaseModel):
    """The personal and professional information used by the copilot."""

    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=1)
    email: str = Field(min_length=3)
    phone: str = Field(min_length=1)
    location: str = Field(min_length=1)
    github_url: HttpUrl
    linkedin_url: HttpUrl
    portfolio_url: HttpUrl | None = None
    target_roles: list[str] = Field(
        min_length=1,
        validation_alias=AliasChoices("target_roles", "desired_job_titles"),
    )
    minimum_salary: int | None = Field(default=None, ge=0)
    work_modes: list[str] = Field(min_length=1)
    preferred_locations: list[str] = Field(default_factory=list)
    skills: list[str] = Field(min_length=1)
    experience_summary: str | None = None
    resume_pdf_path: Path | None = None
    screening_answers: ScreeningAnswers

    @property
    def desired_job_titles(self) -> list[str]:
        return self.target_roles


def load_profile(path: Path) -> Profile:
    """Load and validate a profile JSON file."""

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise FileNotFoundError(
            f"Profile file was not found: {path}. Copy profile.example.json to profile.json first."
        ) from error
    except json.JSONDecodeError as error:
        raise ValueError(f"Profile file is not valid JSON: {path}") from error

    profile = Profile.model_validate(data)
    if profile.resume_pdf_path is not None and not profile.resume_pdf_path.is_absolute():
        profile = profile.model_copy(
            update={
                "resume_pdf_path": (
                    path.expanduser().resolve().parent / profile.resume_pdf_path
                ).resolve()
            }
        )
    return profile


def extract_resume_text(path: Path) -> str:
    """Extract selectable text from a local PDF; no OCR or network is used."""

    if not path.is_file():
        raise FileNotFoundError(f"Resume PDF was not found: {path}")
    try:
        reader = PdfReader(str(path))
        text = "\n".join(page.extract_text() or "" for page in reader.pages).strip()
    except (OSError, ValueError, PdfReadError) as error:
        raise ValueError(f"Could not extract text from resume PDF: {path}") from error
    if not text:
        raise ValueError(
            "The resume PDF contains no selectable text; scanned PDFs need OCR."
        )
    return text[:30_000]


def main() -> int:
    """Validate a profile from the command line."""

    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("profile.json")
    try:
        profile = load_profile(path)
    except (FileNotFoundError, ValueError, ValidationError) as error:
        print(f"Profile validation failed: {error}", file=sys.stderr)
        return 1

    print(f"Profile is valid for {profile.full_name}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
