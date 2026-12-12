import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from job_copilot.profile import Profile, load_profile


EXAMPLE_PATH = Path(__file__).parents[1] / "profile.example.json"


def test_example_profile_loads() -> None:
    profile = load_profile(EXAMPLE_PATH)

    assert profile.full_name == "Your Name"
    assert "Python" in profile.skills


def test_unknown_fields_are_rejected(tmp_path: Path) -> None:
    data = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
    data["unexpected_field"] = "do not silently accept this"
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ValidationError):
        load_profile(path)


def test_negative_salary_is_rejected() -> None:
    data = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
    data["minimum_salary"] = -1

    with pytest.raises(ValidationError):
        Profile.model_validate(data)


def test_relative_resume_path_is_resolved_from_profile_location(tmp_path: Path) -> None:
    data = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
    data["resume_pdf_path"] = "documents/resume.pdf"
    profile_file = tmp_path / "profile.json"
    profile_file.write_text(json.dumps(data), encoding="utf-8")

    profile = load_profile(profile_file)

    assert profile.resume_pdf_path == tmp_path / "documents" / "resume.pdf"
