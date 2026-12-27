"""Local web dashboard for reviewing stored jobs and opening the safe demo."""

from __future__ import annotations

import argparse
import base64
import binascii
import csv
import hashlib
import io
import json
import re
import sys
import uuid
import zipfile
from dataclasses import replace
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlsplit

import httpx
from pydantic_ai.exceptions import ModelHTTPError, UnexpectedModelBehavior
from playwright.sync_api import Error as PlaywrightError
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from job_copilot.autofill_agent import PrefillReport, run_autofill
from job_copilot.browser_prefill import PrefillSessionManager
from job_copilot.config import Settings, load_settings
from job_copilot.export import job_export_row
from job_copilot.ingestion import (
    FetchAndScoreResult,
    JobSourcesConfig,
    _canonical_job_url,
    fetch_and_score_sources,
    html_to_text,
    load_sources,
)
from job_copilot.jobs import Job, JobCreate, JobRepository, JobStatus
from job_copilot.logging_config import get_logger, log_event
from job_copilot.matcher import format_ollama_error, score_discovered_jobs, score_one_job
from job_copilot.profile import Profile, extract_resume_text, load_profile
from job_copilot.tasks import BackgroundTaskManager

_LOGGER = get_logger("job_copilot.dashboard")


class StatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: JobStatus
    submission_confirmed: bool = False


PrefillRunner = Callable[[Path, str], PrefillReport | bool | None]
ScoreRunner = Callable[[Path, JobRepository, int], Job]
FetchRunner = Callable[[Path, Path, JobRepository], FetchAndScoreResult]


def _dashboard_page_path() -> Path:
    return Path(__file__).resolve().parent / "assets" / "dashboard.html"


def _extension_dir() -> Path:
    candidate = Path(__file__).resolve().parents[2] / "extension"
    if candidate.is_dir():
        return candidate
    return Path.cwd() / "extension"


def _run_dashboard_prefill(profile_path: Path, job_url: str) -> PrefillReport | None:
    profile = load_profile(profile_path)
    return run_autofill(profile, job_url)


def _run_dashboard_score(
    profile_path: Path,
    repository: JobRepository,
    job_id: int,
) -> Job:
    profile = load_profile(profile_path)
    return score_one_job(profile, repository, job_id)[0]


def _run_dashboard_fetch(
    sources_path: Path,
    profile_path: Path,
    repository: JobRepository,
) -> FetchAndScoreResult:
    profile = load_profile(profile_path) if profile_path.is_file() else None
    return fetch_and_score_sources(
        sources_path,
        profile,
        repository,
        check_ollama=True,
    )


def _default_india_profile() -> dict[str, object]:
    return {
        "full_name": "",
        "email": "",
        "phone": "",
        "location": "Bengaluru, India",
        "github_url": "https://github.com/your-username",
        "linkedin_url": "https://www.linkedin.com/in/your-username",
        "portfolio_url": None,
        "target_roles": ["Software Engineer", "Backend Engineer"],
        "minimum_salary": 1200000,
        "work_modes": ["Hybrid", "Remote"],
        "preferred_locations": ["Bengaluru", "Hyderabad", "Pune", "Remote - India"],
        "skills": ["Python", "SQL"],
        "experience_summary": "",
        "resume_pdf_path": None,
        "screening_answers": {
            "work_authorization": "Authorized to work in India",
            "notice_period": "30 days",
            "years_experience": None,
            "requires_sponsorship": False,
            "current_ctc": None,
            "expected_ctc": None,
            "core_stack": ["Python", "SQL"],
            "custom_answers": {},
        },
    }


def _make_handler(
    repository: JobRepository,
    profile_path: Path,
    prefill_runner: PrefillRunner,
    score_runner: ScoreRunner,
    sources_path: Path,
    fetch_runner: FetchRunner,
    session_manager: PrefillSessionManager,
    task_manager: BackgroundTaskManager,
) -> type[BaseHTTPRequestHandler]:
    runtime_settings: dict[str, Settings | None] = {"value": None}

    def current_settings() -> Settings:
        if runtime_settings["value"] is None:
            runtime_settings["value"] = load_settings()
        return runtime_settings["value"]

    class DashboardHandler(BaseHTTPRequestHandler):
        def do_OPTIONS(self) -> None:
            self.send_response(HTTPStatus.NO_CONTENT)
            self._send_cors_headers()
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()

        def do_GET(self) -> None:
            if not self._validate_host_header():
                return
            parsed = urlsplit(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)
            if path in {
                "/",
                "/home",
                "/jobs",
                "/applications",
                "/sources",
                "/profile",
                "/preferences",
                "/extension",
                "/settings",
            }:
                self._send_dashboard()
            elif path == "/api/health":
                self._send_health()
            elif path == "/api/jobs":
                self._send_jobs(query)
            elif path == "/api/jobs/lookup":
                self._lookup_job(query)
            elif path == "/api/summary":
                self._send_summary()
            elif path == "/api/profile":
                self._send_profile()
            elif path == "/api/sources":
                self._send_sources()
            elif path == "/api/ollama/status":
                self._send_ollama_status()
            elif path == "/api/extension/download":
                self._send_extension_zip()
            elif path.startswith("/api/tasks/"):
                self._send_task_status(path)
            elif path.startswith("/api/prefill/") and path.endswith("/tabs"):
                self._list_prefill_tabs(path)
            elif path in {"/api/jobs/export.csv", "/api/jobs/export.json"}:
                self._send_export(path, query)
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})

        def do_POST(self) -> None:
            if not self._validate_host_header():
                return
            parsed = urlsplit(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)
            if path == "/api/jobs/status":
                self._upsert_job_status()
            elif path.startswith("/api/jobs/") and path.endswith("/status"):
                self._update_status(path)
            elif path == "/api/jobs":
                self._create_job()
            elif path == "/api/jobs/score-discovered":
                self._score_discovered(query)
            elif path == "/api/jobs/retry-failed":
                self._retry_failed()
            elif path == "/api/profile":
                self._save_profile()
            elif path == "/api/settings":
                self._save_settings()
            elif path == "/api/profile/resume-preview":
                self._preview_resume()
            elif path == "/api/profile/resume-upload":
                self._upload_resume()
            elif path == "/api/profile/learn":
                self._learn_profile_answers()
            elif path == "/api/sources":
                self._save_sources()
            elif path == "/api/sources/fetch":
                self._fetch_sources(query)
            elif path.startswith("/api/jobs/") and path.endswith("/score"):
                self._score_job(path)
            elif path.startswith("/api/jobs/") and path.endswith("/prefill/start"):
                self._start_prefill_session(path)
            elif path.startswith("/api/prefill/") and path.endswith("/fill"):
                self._fill_prefill_session(path)
            elif path.startswith("/api/prefill/") and path.endswith("/cancel"):
                self._cancel_prefill_session(path)
            elif path.startswith("/api/jobs/") and path.endswith("/prefill"):
                self._open_prefill(path)
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})

        def _send_dashboard(self) -> None:
            try:
                content = _dashboard_page_path().read_bytes()
            except OSError as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Dashboard page could not be loaded: {error}"},
                )
                return

            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(content)

        def _send_jobs(self, query: dict[str, list[str]] | None = None) -> None:
            query = query or {}
            limit: int | None = None
            offset = 0
            try:
                if "limit" in query and query["limit"][0].strip():
                    limit = max(1, min(int(query["limit"][0]), 500))
                if "offset" in query and query["offset"][0].strip():
                    offset = max(0, int(query["offset"][0]))
            except ValueError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid limit or offset."})
                return
            try:
                all_jobs = repository.list()
                total = len(all_jobs)
                sliced = all_jobs[offset : offset + limit] if limit is not None else all_jobs[offset:]
                jobs = [
                    {
                        **job.model_dump(mode="json"),
                        "job_description": html_to_text(job.job_description),
                    }
                    for job in sliced
                ]
            except SQLAlchemyError as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Jobs could not be loaded: {error}"},
                )
                return
            self._send_json(HTTPStatus.OK, {"jobs": jobs, "total": total, "offset": offset, "limit": limit})

        def _send_summary(self) -> None:
            try:
                jobs = repository.list()
            except SQLAlchemyError as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Summary could not be loaded: {error}"},
                )
                return

            scores = [job.fit_score for job in jobs if job.fit_score is not None]
            status_counts = {
                status.value: sum(job.status == status for job in jobs)
                for status in JobStatus
            }
            summary = {
                "total": len(jobs),
                "average_fit_score": (
                    round(sum(scores) / len(scores), 1) if scores else None
                ),
                "by_status": status_counts,
            }
            self._send_json(HTTPStatus.OK, summary)

        def _send_export(self, path: str, query: dict[str, list[str]]) -> None:
            status = None
            status_values = query.get("status")
            if status_values:
                try:
                    status = JobStatus(status_values[0])
                except ValueError:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "Invalid status filter."},
                    )
                    return

            try:
                rows = [
                    job_export_row(job)
                    for job in repository.list(status)
                ]
            except SQLAlchemyError as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Jobs could not be exported: {error}"},
                )
                return

            if path.endswith(".json"):
                content = json.dumps(rows, indent=2).encode("utf-8")
                content_type = "application/json"
                filename = "job-history.json"
            else:
                fieldnames = [
                    "id", "title", "company", "url", "location", "work_mode",
                    "fit_score", "missing_skills", "status",
                ]
                output = io.StringIO(newline="")
                writer = csv.DictWriter(output, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(rows)
                content = output.getvalue().encode("utf-8")
                content_type = "text/csv"
                filename = "job-history.csv"

            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header(
                "Content-Disposition",
                f'attachment; filename="{filename}"',
            )
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(content)

        def _create_job(self) -> None:
            try:
                job_data = JobCreate.model_validate(self._read_json(100_000))
            except (json.JSONDecodeError, ValueError, ValidationError) as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                return
            try:
                job = repository.add(job_data)
            except ValueError as error:
                self._send_json(HTTPStatus.CONFLICT, {"error": str(error)})
                return
            except SQLAlchemyError as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Job could not be saved: {error}"},
                )
                return
            self._send_json(HTTPStatus.CREATED, {"job": job.model_dump(mode="json")})

        def _score_job(self, path: str) -> None:
            job_id = self._job_id(path, "score")
            if job_id is None:
                return
            try:
                current_job = repository.get(job_id)
            except SQLAlchemyError as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Job could not be loaded for scoring: {error}"},
                )
                return
            if current_job is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Job not found."})
                return
            if current_job.status != JobStatus.DISCOVERED:
                self._send_json(
                    HTTPStatus.CONFLICT,
                    {"error": "Only DISCOVERED jobs can be scored."},
                )
                return
            try:
                job = score_runner(profile_path, repository, job_id)
            except KeyError:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Job not found."})
                return
            except (ModelHTTPError, UnexpectedModelBehavior, httpx.HTTPError) as error:
                failure_message = format_ollama_error(error)
                try:
                    failed_job = repository.get(job_id)
                    if failed_job is not None and failed_job.status in {
                        JobStatus.DISCOVERED,
                        JobStatus.SCORED,
                    }:
                        repository.update_status(job_id, JobStatus.FAILED)
                except (KeyError, SQLAlchemyError, ValueError) as status_error:
                    failure_message += (
                        f"; additionally failed to mark job FAILED: {status_error}"
                    )
                self._send_json(
                    HTTPStatus.BAD_GATEWAY,
                    {"error": f"Job scoring failed: {failure_message}"},
                )
                return
            except (OSError, ValueError, ValidationError) as error:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": f"Job scoring could not start: {error}"},
                )
                return
            except SQLAlchemyError as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Job could not be scored: {error}"},
                )
                return
            self._send_json(HTTPStatus.OK, {"job": job.model_dump(mode="json")})

        def _update_status(self, path: str) -> None:
            job_id = self._job_id(path, "status")
            if job_id is None:
                return
            try:
                update = StatusUpdate.model_validate(self._read_json())
                if update.status == JobStatus.FILLED:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "Only a completed browser prefill can mark a job FILLED."},
                    )
                    return
                if (
                    update.status == JobStatus.APPLIED
                    and not update.submission_confirmed
                ):
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "Confirm that you personally submitted the application."},
                    )
                    return
                job = repository.update_status(job_id, update.status)
            except (ValueError, ValidationError, json.JSONDecodeError) as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                return
            except KeyError:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Job not found."})
                return
            except SQLAlchemyError as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Job status could not be updated: {error}"},
                )
                return
            self._send_json(HTTPStatus.OK, {"job": job.model_dump(mode="json")})

        def _send_profile(self) -> None:
            if not profile_path.is_file():
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "exists": False,
                        "profile": _default_india_profile(),
                        "resume_available": False,
                        "resume_filename": None,
                    },
                )
                return
            try:
                profile = load_profile(profile_path)
            except (OSError, ValueError, ValidationError) as error:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": f"Profile could not be loaded: {error}"},
                )
                return
            resume_available = (
                profile.resume_pdf_path is not None
                and profile.resume_pdf_path.is_file()
            )
            resume_filename = (
                profile.resume_pdf_path.name
                if profile.resume_pdf_path is not None
                else None
            )
            self._send_json(
                HTTPStatus.OK,
                {
                    "exists": True,
                    "profile": profile.model_dump(mode="json"),
                    "resume_available": resume_available,
                    "resume_filename": resume_filename,
                },
            )

        def _save_profile(self) -> None:
            try:
                raw = self._read_json(50_000)
                profile = Profile.model_validate(raw)
                profile_path.parent.mkdir(parents=True, exist_ok=True)
                profile_path.write_text(
                    json.dumps(profile.model_dump(mode="json"), indent=2),
                    encoding="utf-8",
                )
            except (json.JSONDecodeError, OSError, ValueError, ValidationError) as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                return
            self._send_json(
                HTTPStatus.OK,
                {"exists": True, "profile": profile.model_dump(mode="json")},
            )

        def _send_sources(self) -> None:
            if not sources_path.is_file():
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "exists": False,
                        "sources": {
                            "india_only": True,
                            "job_type": "all",
                            "greenhouse": [],
                            "lever": [],
                            "ashby": [],
                            "remotive": False,
                            "arbeitnow": False,
                        },
                    },
                )
                return
            try:
                config = load_sources(sources_path)
            except (OSError, ValueError, ValidationError) as error:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": f"Sources could not be loaded: {error}"},
                )
                return
            self._send_json(
                HTTPStatus.OK,
                {"exists": True, "sources": config.model_dump(mode="json")},
            )

        def _send_ollama_status(self) -> None:
            try:
                settings = current_settings()
                response = httpx.get(f"{settings.ollama_base_url}/models", timeout=1.5)
                online = response.status_code < 500
                models: list[str] = []
                if online:
                    try:
                        payload = response.json()
                        if isinstance(payload, dict) and isinstance(payload.get("data"), list):
                            models = [
                                str(item.get("id"))
                                for item in payload["data"]
                                if isinstance(item, dict) and item.get("id")
                            ]
                    except ValueError:
                        pass
                try:
                    total_jobs = len(repository.list())
                except SQLAlchemyError:
                    total_jobs = None
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "online": online,
                        "base_url": settings.ollama_base_url,
                        "model": settings.ollama_model,
                        "minimum_fit_score": settings.minimum_fit_score,
                        "database_path": settings.database_path,
                        "total_jobs": total_jobs,
                        "available_models": models,
                    },
                )
            except (httpx.HTTPError, ValueError) as error:
                settings_info: dict[str, object] = {}
                try:
                    s = current_settings()
                    settings_info = {
                        "base_url": s.ollama_base_url,
                        "model": s.ollama_model,
                        "minimum_fit_score": s.minimum_fit_score,
                        "database_path": s.database_path,
                    }
                except ValueError:
                    pass
                try:
                    total_jobs = len(repository.list())
                except SQLAlchemyError:
                    total_jobs = None
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "online": False,
                        **settings_info,
                        "total_jobs": total_jobs,
                        "available_models": [],
                        "error": str(error),
                    },
                )

        def _save_settings(self) -> None:
            try:
                body = self._read_json(4096)
                if not isinstance(body, dict):
                    raise ValueError("Settings payload must be a JSON object.")
                base = current_settings()
                model = str(body.get("ollama_model", base.ollama_model)).strip()
                if not model:
                    raise ValueError("ollama_model must not be empty.")
                min_score = int(body.get("minimum_fit_score", base.minimum_fit_score))
                if not 0 <= min_score <= 100:
                    raise ValueError("minimum_fit_score must be between 0 and 100.")
                updated = replace(base, ollama_model=model, minimum_fit_score=min_score)
                runtime_settings["value"] = updated
            except (json.JSONDecodeError, TypeError, ValueError) as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                return
            self._send_json(
                HTTPStatus.OK,
                {
                    "ollama_model": updated.ollama_model,
                    "minimum_fit_score": updated.minimum_fit_score,
                },
            )

        def _preview_resume(self) -> None:
            try:
                body = self._read_json(8192)
                if not isinstance(body, dict) or not isinstance(body.get("resume_pdf_path"), str):
                    raise ValueError("Provide a valid 'resume_pdf_path' string.")
                raw_path = body["resume_pdf_path"].strip()
                if not raw_path:
                    raise ValueError("Resume PDF path must not be empty.")
                candidate = Path(raw_path).expanduser()
                if not candidate.is_absolute():
                    candidate = (profile_path.expanduser().resolve().parent / candidate).resolve()
                if candidate.suffix.casefold() != ".pdf":
                    raise ValueError("Resume path must point to a .pdf file.")
                text = extract_resume_text(candidate)
            except (json.JSONDecodeError, OSError, ValueError) as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                return
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "resolved_path": str(candidate),
                    "char_count": len(text),
                    "preview": text[:500],
                },
            )

        def _upload_resume(self) -> None:
            try:
                body = self._read_json(14_000_000)
                if not isinstance(body, dict):
                    raise ValueError("Upload payload must be a JSON object.")
                raw_name = str(body.get("filename") or "resume.pdf").strip()
                raw_b64 = body.get("content_base64")
                if not isinstance(raw_b64, str) or not raw_b64.strip():
                    raise ValueError("A base64-encoded PDF is required.")
                if "," in raw_b64 and raw_b64.lstrip().startswith("data:"):
                    raw_b64 = raw_b64.split(",", 1)[1]
                pdf_bytes = base64.b64decode(raw_b64, validate=True)
                if len(pdf_bytes) > 10_000_000:
                    raise ValueError("Resume PDF must be 10 MB or smaller.")
                if not pdf_bytes.startswith(b"%PDF-"):
                    raise ValueError("Uploaded file is not a valid PDF document.")

                base_name = Path(raw_name).name
                safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", base_name)
                if not safe_name.casefold().endswith(".pdf"):
                    safe_name = f"{safe_name}.pdf"

                dest_dir = profile_path.expanduser().resolve().parent
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest_path = (dest_dir / safe_name).resolve()
                if dest_path.parent != dest_dir:
                    raise ValueError("Invalid resume filename.")
                dest_path.write_bytes(pdf_bytes)
                sha256 = hashlib.sha256(pdf_bytes).hexdigest()
                try:
                    text = extract_resume_text(dest_path)
                except ValueError:
                    dest_path.unlink(missing_ok=True)
                    raise

                if profile_path.is_file():
                    try:
                        existing = load_profile(profile_path)
                        updated = existing.model_copy(update={"resume_pdf_path": dest_path})
                        profile_path.write_text(
                            json.dumps(updated.model_dump(mode="json"), indent=2),
                            encoding="utf-8",
                        )
                    except (OSError, ValueError, ValidationError):
                        pass
            except (json.JSONDecodeError, binascii.Error, OSError, ValueError) as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                return

            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "resume_pdf_path": safe_name,
                    "resolved_path": str(dest_path),
                    "sha256": sha256,
                    "char_count": len(text),
                    "preview": text[:500],
                },
            )

        def _learn_profile_answers(self) -> None:
            if not profile_path.is_file():
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "Create profile.json on the dashboard before learning answers."},
                )
                return
            try:
                body = self._read_json(50_000)
                if not isinstance(body, dict) or not isinstance(body.get("updates"), list):
                    raise ValueError("Payload must contain an 'updates' list.")
                existing = load_profile(profile_path)
                data = existing.model_dump(mode="json")
                sa = data.setdefault("screening_answers", {})
                custom = dict(sa.get("custom_answers") or {})

                top_level_map = {
                    "Full name": "full_name",
                    "Email": "email",
                    "Phone": "phone",
                    "Location": "location",
                    "LinkedIn": "linkedin_url",
                    "GitHub": "github_url",
                    "Portfolio": "portfolio_url",
                    "Experience summary": "experience_summary",
                }
                screening_map = {
                    "Work authorization": "work_authorization",
                    "Notice period": "notice_period",
                    "Years of experience": "years_experience",
                    "Current CTC": "current_ctc",
                    "Expected CTC": "expected_ctc",
                }

                updated_fields: list[str] = []
                learned_questions: list[str] = []

                for item in body["updates"]:
                    if not isinstance(item, dict):
                        continue
                    question = str(item.get("question") or "").strip()
                    answer = str(item.get("answer") or "").strip()
                    field_key = item.get("field_key")
                    if not answer:
                        continue
                    if isinstance(field_key, str) and field_key in top_level_map:
                        data[top_level_map[field_key]] = answer
                        updated_fields.append(field_key)
                    elif isinstance(field_key, str) and field_key in screening_map:
                        sa[screening_map[field_key]] = answer
                        updated_fields.append(field_key)
                    elif field_key == "Sponsorship" and answer.casefold() in {"yes", "no", "true", "false"}:
                        sa["requires_sponsorship"] = answer.casefold() in {"yes", "true"}
                        updated_fields.append("Sponsorship")
                    elif question:
                        custom[question] = answer
                        learned_questions.append(question)

                sa["custom_answers"] = custom
                validated = Profile.model_validate(data)
                profile_path.write_text(
                    json.dumps(validated.model_dump(mode="json"), indent=2),
                    encoding="utf-8",
                )
            except (json.JSONDecodeError, OSError, ValueError, ValidationError) as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                return

            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "updated_fields": updated_fields,
                    "learned_questions": learned_questions,
                    "learned_count": len(updated_fields) + len(learned_questions),
                    "profile": validated.model_dump(mode="json"),
                },
            )

        def _send_extension_zip(self) -> None:
            ext_dir = _extension_dir()
            if not ext_dir.is_dir() or not (ext_dir / "manifest.json").is_file():
                self._send_json(
                    HTTPStatus.NOT_FOUND,
                    {"error": "Extension directory was not found."},
                )
                return
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for item in sorted(ext_dir.iterdir()):
                    if item.is_file():
                        zf.write(item, arcname=f"job-copilot-extension/{item.name}")
            content = buffer.getvalue()
            self.send_response(HTTPStatus.OK)
            self._send_cors_headers()
            self.send_header("Content-Type", "application/zip")
            self.send_header(
                "Content-Disposition",
                'attachment; filename="job-copilot-extension.zip"',
            )
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(content)

        def _send_task_status(self, path: str) -> None:
            task_id = path[len("/api/tasks/") :].strip("/")
            if not task_id:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid task id."})
                return
            record = task_manager.get(task_id)
            if record is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Task not found."})
                return
            self._send_json(HTTPStatus.OK, record)

        def _score_discovered(self, query: dict[str, list[str]] | None = None) -> None:
            query = query or {}
            if query.get("async") == ["1"]:
                active_settings = current_settings()

                def run_bg() -> dict[str, object]:
                    profile = load_profile(profile_path)
                    results, errors = score_discovered_jobs(
                        profile,
                        repository,
                        settings=active_settings,
                    )
                    return {
                        "scored": len(results),
                        "queued": sum(1 for j, _ in results if j.status == JobStatus.QUEUED),
                        "rejected": sum(1 for j, _ in results if j.status == JobStatus.REJECTED),
                        "errors": [f"Job {jid}: {msg}" for jid, msg in errors],
                    }

                record = task_manager.submit("score_discovered", run_bg)
                self._send_json(HTTPStatus.ACCEPTED, record.to_dict())
                return

            try:
                profile = load_profile(profile_path)
                results, errors = score_discovered_jobs(
                    profile,
                    repository,
                    settings=current_settings(),
                )
            except (FileNotFoundError, OSError, ValueError, ValidationError) as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                return
            except SQLAlchemyError as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Database error during batch scoring: {error}"},
                )
                return
            queued = sum(1 for job, _ in results if job.status == JobStatus.QUEUED)
            rejected = sum(1 for job, _ in results if job.status == JobStatus.REJECTED)
            self._send_json(
                HTTPStatus.OK,
                {
                    "scored": len(results),
                    "queued": queued,
                    "rejected": rejected,
                    "errors": [f"Job {job_id}: {msg}" for job_id, msg in errors],
                },
            )

        def _retry_failed(self) -> None:
            try:
                failed_jobs = repository.list(JobStatus.FAILED)
                retried = 0
                for job in failed_jobs:
                    repository.update_status(job.id, JobStatus.DISCOVERED)
                    retried += 1
            except (SQLAlchemyError, ValueError, KeyError) as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Could not retry failed jobs: {error}"},
                )
                return
            self._send_json(HTTPStatus.OK, {"retried": retried})

        def _session_id(self, path: str, action: str) -> str | None:
            prefix = "/api/prefill/"
            suffix = f"/{action}"
            if not path.startswith(prefix) or not path.endswith(suffix):
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})
                return None
            value = path[len(prefix) : -len(suffix)].strip()
            if not value or "/" in value:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid session id."})
                return None
            return value

        def _start_prefill_session(self, path: str) -> None:
            job_id = self._job_id(path, "prefill/start")
            if job_id is None:
                return
            try:
                job = repository.get(job_id)
                if job is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Job not found."})
                    return
                if job.status != JobStatus.QUEUED:
                    self._send_json(
                        HTTPStatus.CONFLICT,
                        {"error": "Only QUEUED jobs can be opened for autofill."},
                    )
                    return
                session_id, tabs = session_manager.start(job_id, str(job.url))
            except (OSError, ValueError, PlaywrightError) as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Could not open browser session: {error}"},
                )
                return
            self._send_json(
                HTTPStatus.OK,
                {"session_id": session_id, "job_id": job_id, "tabs": tabs},
            )

        def _list_prefill_tabs(self, path: str) -> None:
            session_id = self._session_id(path, "tabs")
            if session_id is None:
                return
            try:
                tabs = session_manager.list_tabs(session_id)
            except KeyError:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Prefill session not found."})
                return
            except (PlaywrightError, OSError) as error:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(error)})
                return
            self._send_json(HTTPStatus.OK, {"tabs": tabs})

        def _fill_prefill_session(self, path: str) -> None:
            session_id = self._session_id(path, "fill")
            if session_id is None:
                return
            try:
                body = self._read_json(1024)
                if not isinstance(body, dict) or not isinstance(body.get("tab_index"), int):
                    raise ValueError("Provide an integer 'tab_index'.")
                profile = load_profile(profile_path)
                tabs = session_manager.list_tabs(session_id)
                if not 0 <= body["tab_index"] < len(tabs):
                    raise ValueError("Selected browser tab index is out of range.")
                target_job_id = session_manager.job_id_for(session_id)
                existing_job = repository.get(target_job_id)
                job_id, report = session_manager.fill(
                    session_id,
                    body["tab_index"],
                    profile,
                    cover_note=existing_job.tailored_cover_note if existing_job else None,
                )
                job = repository.mark_filled(job_id)
            except KeyError:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Prefill session or job not found."})
                return
            except (json.JSONDecodeError, ValueError, ValidationError, FileNotFoundError) as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                return
            except (PlaywrightError, OSError, SQLAlchemyError) as error:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(error)})
                return
            self._send_json(
                HTTPStatus.OK,
                {
                    "job": job.model_dump(mode="json"),
                    "prefill_report": report.to_dict(),
                    "message": f"Form prefilled ({report.summary()}). Review in browser and submit manually if ready.",
                },
            )

        def _cancel_prefill_session(self, path: str) -> None:
            session_id = self._session_id(path, "cancel")
            if session_id is None:
                return
            session_manager.close(session_id)
            self._send_json(
                HTTPStatus.OK,
                {
                    "closed": True,
                    "message": "Prefill cancelled; no profile data was entered and status is unchanged.",
                },
            )

        def _save_sources(self) -> None:
            try:
                raw = self._read_json(50_000)
                config = JobSourcesConfig.model_validate(raw)
                sources_path.parent.mkdir(parents=True, exist_ok=True)
                sources_path.write_text(
                    json.dumps(config.model_dump(mode="json"), indent=2),
                    encoding="utf-8",
                )
            except (json.JSONDecodeError, OSError, ValueError, ValidationError) as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                return
            self._send_json(
                HTTPStatus.OK,
                {"exists": True, "sources": config.model_dump(mode="json")},
            )

        def _send_ollama_status(self) -> None:
            try:
                settings = current_settings()
                response = httpx.get(f"{settings.ollama_base_url}/models", timeout=1.5)
                online = response.status_code < 500
                models: list[str] = []
                if online:
                    try:
                        payload = response.json()
                        if isinstance(payload, dict) and isinstance(payload.get("data"), list):
                            models = [
                                str(item.get("id"))
                                for item in payload["data"]
                                if isinstance(item, dict) and item.get("id")
                            ]
                    except ValueError:
                        pass
                try:
                    total_jobs = len(repository.list())
                except SQLAlchemyError:
                    total_jobs = None
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "online": online,
                        "base_url": settings.ollama_base_url,
                        "model": settings.ollama_model,
                        "minimum_fit_score": settings.minimum_fit_score,
                        "database_path": settings.database_path,
                        "total_jobs": total_jobs,
                        "available_models": models,
                    },
                )
            except (httpx.HTTPError, ValueError) as error:
                settings_info: dict[str, object] = {}
                try:
                    s = current_settings()
                    settings_info = {
                        "base_url": s.ollama_base_url,
                        "model": s.ollama_model,
                        "minimum_fit_score": s.minimum_fit_score,
                        "database_path": s.database_path,
                    }
                except ValueError:
                    pass
                try:
                    total_jobs = len(repository.list())
                except SQLAlchemyError:
                    total_jobs = None
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "online": False,
                        **settings_info,
                        "total_jobs": total_jobs,
                        "available_models": [],
                        "error": str(error),
                    },
                )

        def _save_settings(self) -> None:
            try:
                body = self._read_json(4096)
                if not isinstance(body, dict):
                    raise ValueError("Settings payload must be a JSON object.")
                base = current_settings()
                model = str(body.get("ollama_model", base.ollama_model)).strip()
                if not model:
                    raise ValueError("ollama_model must not be empty.")
                min_score = int(body.get("minimum_fit_score", base.minimum_fit_score))
                if not 0 <= min_score <= 100:
                    raise ValueError("minimum_fit_score must be between 0 and 100.")
                updated = replace(base, ollama_model=model, minimum_fit_score=min_score)
                runtime_settings["value"] = updated
            except (json.JSONDecodeError, TypeError, ValueError) as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                return
            self._send_json(
                HTTPStatus.OK,
                {
                    "ollama_model": updated.ollama_model,
                    "minimum_fit_score": updated.minimum_fit_score,
                },
            )

        def _preview_resume(self) -> None:
            try:
                body = self._read_json(8192)
                if not isinstance(body, dict) or not isinstance(body.get("resume_pdf_path"), str):
                    raise ValueError("Provide a valid 'resume_pdf_path' string.")
                raw_path = body["resume_pdf_path"].strip()
                if not raw_path:
                    raise ValueError("Resume PDF path must not be empty.")
                candidate = Path(raw_path).expanduser()
                if not candidate.is_absolute():
                    candidate = (profile_path.expanduser().resolve().parent / candidate).resolve()
                if candidate.suffix.casefold() != ".pdf":
                    raise ValueError("Resume path must point to a .pdf file.")
                text = extract_resume_text(candidate)
            except (json.JSONDecodeError, OSError, ValueError) as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                return
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "resolved_path": str(candidate),
                    "char_count": len(text),
                    "preview": text[:500],
                },
            )

        def _upload_resume(self) -> None:
            try:
                body = self._read_json(14_000_000)
                if not isinstance(body, dict):
                    raise ValueError("Upload payload must be a JSON object.")
                raw_name = str(body.get("filename") or "resume.pdf").strip()
                raw_b64 = body.get("content_base64")
                if not isinstance(raw_b64, str) or not raw_b64.strip():
                    raise ValueError("A base64-encoded PDF is required.")
                if "," in raw_b64 and raw_b64.lstrip().startswith("data:"):
                    raw_b64 = raw_b64.split(",", 1)[1]
                pdf_bytes = base64.b64decode(raw_b64, validate=True)
                if len(pdf_bytes) > 10_000_000:
                    raise ValueError("Resume PDF must be 10 MB or smaller.")
                if not pdf_bytes.startswith(b"%PDF-"):
                    raise ValueError("Uploaded file is not a valid PDF document.")

                base_name = Path(raw_name).name
                safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", base_name)
                if not safe_name.casefold().endswith(".pdf"):
                    safe_name = f"{safe_name}.pdf"

                dest_dir = profile_path.expanduser().resolve().parent
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest_path = (dest_dir / safe_name).resolve()
                if dest_path.parent != dest_dir:
                    raise ValueError("Invalid resume filename.")
                dest_path.write_bytes(pdf_bytes)
                sha256 = hashlib.sha256(pdf_bytes).hexdigest()
                try:
                    text = extract_resume_text(dest_path)
                except ValueError:
                    dest_path.unlink(missing_ok=True)
                    raise

                if profile_path.is_file():
                    try:
                        existing = load_profile(profile_path)
                        updated = existing.model_copy(update={"resume_pdf_path": dest_path})
                        profile_path.write_text(
                            json.dumps(updated.model_dump(mode="json"), indent=2),
                            encoding="utf-8",
                        )
                    except (OSError, ValueError, ValidationError):
                        pass
            except (json.JSONDecodeError, binascii.Error, OSError, ValueError) as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                return

            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "resume_pdf_path": safe_name,
                    "resolved_path": str(dest_path),
                    "sha256": sha256,
                    "char_count": len(text),
                    "preview": text[:500],
                },
            )

        def _learn_profile_answers(self) -> None:
            if not profile_path.is_file():
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "Create profile.json on the dashboard before learning answers."},
                )
                return
            try:
                body = self._read_json(50_000)
                if not isinstance(body, dict) or not isinstance(body.get("updates"), list):
                    raise ValueError("Payload must contain an 'updates' list.")
                existing = load_profile(profile_path)
                data = existing.model_dump(mode="json")
                sa = data.setdefault("screening_answers", {})
                custom = dict(sa.get("custom_answers") or {})

                top_level_map = {
                    "Full name": "full_name",
                    "Email": "email",
                    "Phone": "phone",
                    "Location": "location",
                    "LinkedIn": "linkedin_url",
                    "GitHub": "github_url",
                    "Portfolio": "portfolio_url",
                    "Experience summary": "experience_summary",
                }
                screening_map = {
                    "Work authorization": "work_authorization",
                    "Notice period": "notice_period",
                    "Years of experience": "years_experience",
                    "Current CTC": "current_ctc",
                    "Expected CTC": "expected_ctc",
                }

                updated_fields: list[str] = []
                learned_questions: list[str] = []

                for item in body["updates"]:
                    if not isinstance(item, dict):
                        continue
                    question = str(item.get("question") or "").strip()
                    answer = str(item.get("answer") or "").strip()
                    field_key = item.get("field_key")
                    if not answer:
                        continue
                    if isinstance(field_key, str) and field_key in top_level_map:
                        data[top_level_map[field_key]] = answer
                        updated_fields.append(field_key)
                    elif isinstance(field_key, str) and field_key in screening_map:
                        sa[screening_map[field_key]] = answer
                        updated_fields.append(field_key)
                    elif field_key == "Sponsorship" and answer.casefold() in {"yes", "no", "true", "false"}:
                        sa["requires_sponsorship"] = answer.casefold() in {"yes", "true"}
                        updated_fields.append("Sponsorship")
                    elif question:
                        custom[question] = answer
                        learned_questions.append(question)

                sa["custom_answers"] = custom
                validated = Profile.model_validate(data)
                profile_path.write_text(
                    json.dumps(validated.model_dump(mode="json"), indent=2),
                    encoding="utf-8",
                )
            except (json.JSONDecodeError, OSError, ValueError, ValidationError) as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                return

            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "updated_fields": updated_fields,
                    "learned_questions": learned_questions,
                    "learned_count": len(updated_fields) + len(learned_questions),
                    "profile": validated.model_dump(mode="json"),
                },
            )

        def _send_extension_zip(self) -> None:
            ext_dir = _extension_dir()
            if not ext_dir.is_dir() or not (ext_dir / "manifest.json").is_file():
                self._send_json(
                    HTTPStatus.NOT_FOUND,
                    {"error": "Extension directory was not found."},
                )
                return
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for item in sorted(ext_dir.iterdir()):
                    if item.is_file():
                        zf.write(item, arcname=f"job-copilot-extension/{item.name}")
            content = buffer.getvalue()
            self.send_response(HTTPStatus.OK)
            self._send_cors_headers()
            self.send_header("Content-Type", "application/zip")
            self.send_header(
                "Content-Disposition",
                'attachment; filename="job-copilot-extension.zip"',
            )
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(content)

        def _send_task_status(self, path: str) -> None:
            task_id = path[len("/api/tasks/") :].strip("/")
            if not task_id:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid task id."})
                return
            record = task_manager.get(task_id)
            if record is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Task not found."})
                return
            self._send_json(HTTPStatus.OK, record)

        def _score_discovered(self, query: dict[str, list[str]] | None = None) -> None:
            query = query or {}
            if query.get("async") == ["1"]:
                active_settings = current_settings()

                def run_bg() -> dict[str, object]:
                    profile = load_profile(profile_path)
                    results, errors = score_discovered_jobs(
                        profile,
                        repository,
                        settings=active_settings,
                    )
                    return {
                        "scored": len(results),
                        "queued": sum(1 for j, _ in results if j.status == JobStatus.QUEUED),
                        "rejected": sum(1 for j, _ in results if j.status == JobStatus.REJECTED),
                        "errors": [f"Job {jid}: {msg}" for jid, msg in errors],
                    }

                record = task_manager.submit("score_discovered", run_bg)
                self._send_json(HTTPStatus.ACCEPTED, record.to_dict())
                return

            try:
                profile = load_profile(profile_path)
                results, errors = score_discovered_jobs(
                    profile,
                    repository,
                    settings=current_settings(),
                )
            except (FileNotFoundError, OSError, ValueError, ValidationError) as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                return
            except SQLAlchemyError as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Database error during batch scoring: {error}"},
                )
                return
            queued = sum(1 for job, _ in results if job.status == JobStatus.QUEUED)
            rejected = sum(1 for job, _ in results if job.status == JobStatus.REJECTED)
            self._send_json(
                HTTPStatus.OK,
                {
                    "scored": len(results),
                    "queued": queued,
                    "rejected": rejected,
                    "errors": [f"Job {job_id}: {msg}" for job_id, msg in errors],
                },
            )

        def _retry_failed(self) -> None:
            try:
                failed_jobs = repository.list(JobStatus.FAILED)
                retried = 0
                for job in failed_jobs:
                    repository.update_status(job.id, JobStatus.DISCOVERED)
                    retried += 1
            except (SQLAlchemyError, ValueError, KeyError) as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Could not retry failed jobs: {error}"},
                )
                return
            self._send_json(HTTPStatus.OK, {"retried": retried})

        def _session_id(self, path: str, action: str) -> str | None:
            prefix = "/api/prefill/"
            suffix = f"/{action}"
            if not path.startswith(prefix) or not path.endswith(suffix):
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})
                return None
            value = path[len(prefix) : -len(suffix)].strip()
            if not value or "/" in value:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid session id."})
                return None
            return value

        def _start_prefill_session(self, path: str) -> None:
            job_id = self._job_id(path, "prefill/start")
            if job_id is None:
                return
            try:
                job = repository.get(job_id)
                if job is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Job not found."})
                    return
                if job.status != JobStatus.QUEUED:
                    self._send_json(
                        HTTPStatus.CONFLICT,
                        {"error": "Only QUEUED jobs can be opened for autofill."},
                    )
                    return
                session_id, tabs = session_manager.start(job_id, str(job.url))
            except (OSError, ValueError, PlaywrightError) as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Could not open browser session: {error}"},
                )
                return
            self._send_json(
                HTTPStatus.OK,
                {"session_id": session_id, "job_id": job_id, "tabs": tabs},
            )

        def _list_prefill_tabs(self, path: str) -> None:
            session_id = self._session_id(path, "tabs")
            if session_id is None:
                return
            try:
                tabs = session_manager.list_tabs(session_id)
            except KeyError:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Prefill session not found."})
                return
            except (PlaywrightError, OSError) as error:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(error)})
                return
            self._send_json(HTTPStatus.OK, {"tabs": tabs})

        def _fill_prefill_session(self, path: str) -> None:
            session_id = self._session_id(path, "fill")
            if session_id is None:
                return
            try:
                body = self._read_json(1024)
                if not isinstance(body, dict) or not isinstance(body.get("tab_index"), int):
                    raise ValueError("Provide an integer 'tab_index'.")
                profile = load_profile(profile_path)
                tabs = session_manager.list_tabs(session_id)
                if not 0 <= body["tab_index"] < len(tabs):
                    raise ValueError("Selected browser tab index is out of range.")
                target_job_id = session_manager.job_id_for(session_id)
                existing_job = repository.get(target_job_id)
                job_id, report = session_manager.fill(
                    session_id,
                    body["tab_index"],
                    profile,
                    cover_note=existing_job.tailored_cover_note if existing_job else None,
                )
                job = repository.mark_filled(job_id)
            except KeyError:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Prefill session or job not found."})
                return
            except (json.JSONDecodeError, ValueError, ValidationError, FileNotFoundError) as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                return
            except (PlaywrightError, OSError, SQLAlchemyError) as error:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(error)})
                return
            self._send_json(
                HTTPStatus.OK,
                {
                    "job": job.model_dump(mode="json"),
                    "prefill_report": report.to_dict(),
                    "message": f"Form prefilled ({report.summary()}). Review in browser and submit manually if ready.",
                },
            )

        def _cancel_prefill_session(self, path: str) -> None:
            session_id = self._session_id(path, "cancel")
            if session_id is None:
                return
            session_manager.close(session_id)
            self._send_json(
                HTTPStatus.OK,
                {
                    "closed": True,
                    "message": "Prefill cancelled; no profile data was entered and status is unchanged.",
                },
            )

        def _fetch_sources(self, query: dict[str, list[str]] | None = None) -> None:
            query = query or {}
            if query.get("async") == ["1"]:
                def run_bg() -> dict[str, object]:
                    res = fetch_runner(sources_path, profile_path, repository)
                    return {
                        "fetched": res.fetched,
                        "added": res.added,
                        "duplicates": res.duplicates,
                        "queued": res.queued,
                        "rejected": res.rejected,
                        "board_errors": res.board_errors,
                        "scoring_errors": res.scoring_errors,
                    }

                record = task_manager.submit("fetch_and_score", run_bg)
                self._send_json(HTTPStatus.ACCEPTED, record.to_dict())
                return

            try:
                result = fetch_runner(sources_path, profile_path, repository)
            except (FileNotFoundError, ValueError, ValidationError) as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                return
            except OSError as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Source fetch failed: {error}"},
                )
                return
            except SQLAlchemyError as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Database error during source fetch: {error}"},
                )
                return

            self._send_json(
                HTTPStatus.OK,
                {
                    "fetched": result.fetched,
                    "added": result.added,
                    "duplicates": result.duplicates,
                    "queued": result.queued,
                    "rejected": result.rejected,
                    "board_errors": result.board_errors,
                    "scoring_errors": result.scoring_errors,
                },
            )

        def _open_prefill(self, path: str) -> None:
            job_id = self._job_id(path, "prefill")
            if job_id is None:
                return
            try:
                job = repository.get(job_id)
                if job is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Job not found."})
                    return
                if job.status != JobStatus.QUEUED:
                    self._send_json(
                        HTTPStatus.CONFLICT,
                        {"error": "Only QUEUED jobs can be opened for autofill."},
                    )
                    return
                prefill_result = prefill_runner(profile_path, str(job.url))
                if prefill_result is None or prefill_result is False:
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "job": job.model_dump(mode="json"),
                            "message": "Prefill cancelled; no profile data was entered and status is unchanged.",
                        },
                    )
                    return
                job = repository.mark_filled(job_id)
            except (
                EOFError,
                OSError,
                ValueError,
                ValidationError,
                PlaywrightError,
            ) as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Job application prefill failed: {error}"},
                )
                return
            except KeyError:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Job not found."})
                return
            except SQLAlchemyError as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Job status could not be updated: {error}"},
                )
                return

            payload: dict[str, object] = {"job": job.model_dump(mode="json")}
            if isinstance(prefill_result, PrefillReport):
                payload["prefill_report"] = prefill_result.to_dict()
                payload["message"] = (
                    f"Form prefilled ({prefill_result.summary()}). "
                    "Review it and submit manually if ready."
                )
            self._send_json(HTTPStatus.OK, payload)

        def _job_id(self, path: str, action: str) -> int | None:
            prefix = "/api/jobs/"
            suffix = f"/{action}"
            value = path[len(prefix) : -len(suffix)]
            if not path.startswith(prefix) or not path.endswith(suffix):
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})
                return None
            try:
                job_id = int(value)
            except ValueError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid job id."})
                return None
            if job_id <= 0:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid job id."})
                return None
            return job_id

        def _read_json(self, max_bytes: int = 4096) -> object:
            content_length = self.headers.get("Content-Length")
            if content_length is None:
                raise ValueError("A JSON request body is required.")
            try:
                length = int(content_length)
            except ValueError as error:
                raise ValueError("Invalid Content-Length header.") from error
            if length < 0 or length > max_bytes:
                raise ValueError(
                    f"Request body must be no larger than {max_bytes} bytes."
                )
            body = self.rfile.read(length)
            return json.loads(body)

        def _send_health(self) -> None:
            try:
                repository.list()
            except SQLAlchemyError as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"status": "error", "error": str(error)},
                )
                return
            self._send_json(HTTPStatus.OK, {"status": "ok", "database": "ok"})

        def _lookup_job(self, query: dict[str, list[str]]) -> None:
            raw_url = (query.get("url") or [""])[0].strip()
            if not raw_url:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "Query parameter 'url' is required."},
                )
                return
            canonical = _canonical_job_url(raw_url)
            try:
                jobs = repository.list()
            except SQLAlchemyError as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Lookup failed: {error}"},
                )
                return
            match = next(
                (
                    job
                    for job in jobs
                    if str(job.job_url) == raw_url
                    or _canonical_job_url(str(job.job_url)) == canonical
                ),
                None,
            )
            if match is None:
                self._send_json(HTTPStatus.OK, {"found": False, "job": None})
                return
            self._send_json(
                HTTPStatus.OK,
                {"found": True, "job": match.model_dump(mode="json")},
            )

        def _upsert_job_status(self) -> None:
            try:
                body = self._read_json(16_384)
                if not isinstance(body, dict):
                    raise ValueError("Request body must be a JSON object.")
                raw_url = str(body.get("url") or body.get("job_url") or "").strip()
                job_id = body.get("job_id")
                requested_status = body.get("status")
                target_job = None
                if isinstance(job_id, int):
                    target_job = repository.get(job_id)
                elif raw_url:
                    canonical = _canonical_job_url(raw_url)
                    target_job = next(
                        (
                            j
                            for j in repository.list()
                            if str(j.job_url) == raw_url
                            or _canonical_job_url(str(j.job_url)) == canonical
                        ),
                        None,
                    )
                else:
                    raise ValueError("Provide 'job_id' or 'url'.")

                if target_job is None:
                    if not raw_url:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Job not found."})
                        return
                    parsed_url = urlsplit(raw_url)
                    title = str(body.get("title") or body.get("job_title") or "Visited Job Posting").strip()
                    company = str(
                        body.get("company")
                        or body.get("company_name")
                        or parsed_url.hostname
                        or "Unknown Company"
                    ).strip()
                    description = str(
                        body.get("description")
                        or body.get("job_description")
                        or f"Saved from browser tab: {raw_url}"
                    ).strip()
                    created = repository.add(
                        JobCreate(
                            job_url=_canonical_job_url(raw_url),
                            company_name=company,
                            job_title=title,
                            job_description=description,
                        )
                    )
                    if requested_status in (None, JobStatus.DISCOVERED.value):
                        self._send_json(
                            HTTPStatus.CREATED,
                            {"job": created.model_dump(mode="json"), "created": True},
                        )
                        return
                    target_job = created

                if requested_status is None:
                    self._send_json(
                        HTTPStatus.OK,
                        {"job": target_job.model_dump(mode="json"), "created": False},
                    )
                    return

                next_status = JobStatus(str(requested_status))
                if next_status == JobStatus.APPLIED and not body.get("submission_confirmed"):
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "Confirm that you personally submitted the application."},
                    )
                    return
                if next_status == JobStatus.FILLED:
                    if not body.get("extension_prefilled"):
                        self._send_json(
                            HTTPStatus.BAD_REQUEST,
                            {"error": "Only a completed prefill can mark a job FILLED."},
                        )
                        return
                    if target_job.status == JobStatus.DISCOVERED:
                        target_job = repository.save_evaluation(
                            target_job.id,
                            fit_score=target_job.fit_score or 0,
                            matching_skills=target_job.matching_skills,
                            missing_skills=target_job.missing_skills,
                            tailored_summary=target_job.tailored_summary or "",
                            tailored_cover_note=target_job.tailored_cover_note or "",
                            should_apply=True,
                            preference_mismatches=target_job.preference_mismatches,
                        )
                    updated = repository.mark_filled(target_job.id)
                else:
                    updated = repository.update_status(target_job.id, next_status)
            except (json.JSONDecodeError, ValueError, ValidationError) as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                return
            except KeyError:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Job not found."})
                return
            except SQLAlchemyError as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Job status could not be updated: {error}"},
                )
                return

            self._send_json(
                HTTPStatus.OK,
                {"job": updated.model_dump(mode="json"), "created": False},
            )

        def _validate_host_header(self) -> bool:
            host_header = (self.headers.get("Host") or "").strip().casefold()
            if not host_header:
                return True
            hostname = host_header.split(":", 1)[0]
            if host_header.startswith("[::1]"):
                hostname = "[::1]"
            if hostname not in {"127.0.0.1", "localhost", "[::1]"}:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden Host header."})
                return False
            return True

        def _send_security_headers(self) -> None:
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")

        def _send_cors_headers(self) -> None:
            origin = self.headers.get("Origin", "")
            if origin.startswith("chrome-extension://"):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")

        def _send_json(self, status: HTTPStatus, data: object) -> None:
            request_id = self.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
            content = json.dumps(data).encode("utf-8")
            self.send_response(status)
            self._send_cors_headers()
            self._send_security_headers()
            self.send_header("X-Request-ID", request_id)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(content)
            log_event(
                _LOGGER,
                "http_response",
                request_id=request_id,
                method=self.command,
                path=urlsplit(self.path).path,
                status=int(status),
            )

    return DashboardHandler


def create_dashboard_server(
    repository: JobRepository,
    profile_path: str | Path,
    host: str = "127.0.0.1",
    port: int = 8765,
    prefill_runner: PrefillRunner = _run_dashboard_prefill,
    score_runner: ScoreRunner = _run_dashboard_score,
    sources_path: str | Path = "sources.json",
    fetch_runner: FetchRunner = _run_dashboard_fetch,
    session_manager: PrefillSessionManager | None = None,
    task_manager: BackgroundTaskManager | None = None,
) -> ThreadingHTTPServer:
    """Create a dashboard server; it binds to localhost unless explicitly changed."""

    manager = session_manager or PrefillSessionManager()
    bg_tasks = task_manager or BackgroundTaskManager()
    return ThreadingHTTPServer(
        (host, port),
        _make_handler(
            repository,
            Path(profile_path),
            prefill_runner,
            score_runner,
            Path(sources_path),
            fetch_runner,
            manager,
            bg_tasks,
        ),
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Review locally stored jobs and open a selected application page."
    )
    parser.add_argument("--profile", default="profile.json")
    parser.add_argument("--sources", default="sources.json")
    parser.add_argument("--database", default="jobs.sqlite3")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    session_manager = PrefillSessionManager()
    task_manager = BackgroundTaskManager()
    try:
        repository = JobRepository(args.database)
        server = create_dashboard_server(
            repository,
            args.profile,
            args.host,
            args.port,
            sources_path=args.sources,
            session_manager=session_manager,
            task_manager=task_manager,
        )
    except (OSError, ValueError, SQLAlchemyError) as error:
        print(f"Dashboard could not start: {error}", file=sys.stderr)
        return 1

    host, port = server.server_address[:2]
    print(f"Dashboard running at http://{host}:{port}/ (press Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDashboard stopped.")
    finally:
        task_manager.shutdown()
        session_manager.close_all()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
