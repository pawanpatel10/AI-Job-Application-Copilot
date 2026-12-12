import pytest

from job_copilot.config import validate_ollama_url


@pytest.mark.parametrize(
    "url",
    ["http://localhost:11434/v1", "http://127.0.0.1:11434/v1", "http://[::1]:11434/v1"],
)
def test_local_ollama_urls_are_allowed(url: str) -> None:
    validate_ollama_url(url)


@pytest.mark.parametrize(
    "url",
    ["https://localhost:11434/v1", "http://192.0.2.10:11434/v1", "http://user@localhost"],
)
def test_nonlocal_or_authenticated_model_urls_are_rejected(url: str) -> None:
    with pytest.raises(ValueError, match="local"):
        validate_ollama_url(url)
