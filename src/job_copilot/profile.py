"""Profile data model and JSON loader."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, ValidationError


class ScreeningAnswers(BaseModel):
    """Answers that can be reused for common application questions."""

    model_config = ConfigDict(extra="forbid")

    work_authorization: str = Field(min_length=1)
    notice_period: str = Field(min_length=1)


class Profile(BaseModel):
    """The personal and professional information used by the copilot."""

    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=1)
    email: str = Field(min_length=3)
    phone: str = Field(min_length=1)
    location: str = Field(min_length=1)
    github_url: HttpUrl
    linkedin_url: HttpUrl
    desired_job_titles: list[str] = Field(min_length=1)
    minimum_salary: int | None = Field(default=None, ge=0)
    work_modes: list[str] = Field(min_length=1)
    skills: list[str] = Field(min_length=1)
    screening_answers: ScreeningAnswers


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

    return Profile.model_validate(data)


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
