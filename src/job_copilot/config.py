"""Local-only application settings loaded from environment or a .env file."""

from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass
from urllib.parse import urlsplit

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    database_path: str
    minimum_fit_score: int
    ollama_base_url: str
    ollama_model: str


def load_settings() -> Settings:
    load_dotenv()
    database_path = os.getenv("DATABASE_PATH", "jobs.sqlite3").strip()
    model = os.getenv("OLLAMA_MODEL", "qwen3").strip()
    base_url = os.getenv(
        "OLLAMA_BASE_URL",
        "http://127.0.0.1:11434/v1",
    ).strip()

    try:
        minimum_fit_score = int(os.getenv("MINIMUM_FIT_SCORE", "75"))
    except ValueError as error:
        raise ValueError("MINIMUM_FIT_SCORE must be an integer from 0 to 100.") from error
    if not 0 <= minimum_fit_score <= 100:
        raise ValueError("MINIMUM_FIT_SCORE must be an integer from 0 to 100.")
    if not database_path or not model:
        raise ValueError("DATABASE_PATH and OLLAMA_MODEL must not be empty.")
    validate_ollama_url(base_url)

    return Settings(
        database_path=database_path,
        minimum_fit_score=minimum_fit_score,
        ollama_base_url=base_url.rstrip("/"),
        ollama_model=model,
    )


def validate_ollama_url(base_url: str) -> None:
    parsed = urlsplit(base_url)
    if parsed.scheme != "http" or parsed.username or parsed.password or not parsed.hostname:
        raise ValueError("OLLAMA_BASE_URL must be an unauthenticated local HTTP URL.")

    try:
        is_loopback = ipaddress.ip_address(parsed.hostname).is_loopback
    except ValueError:
        is_loopback = parsed.hostname.casefold() == "localhost"
    if not is_loopback:
        raise ValueError(
            "OLLAMA_BASE_URL must use localhost or a loopback IP; "
            "candidate data is never sent to remote model providers."
        )
