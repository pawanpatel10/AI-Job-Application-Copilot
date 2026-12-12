"""Local web dashboard for reviewing stored jobs and opening the safe demo."""

from __future__ import annotations

import argparse
import csv
import io
import json
import sqlite3
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import Error as PlaywrightError
from pydantic import BaseModel, ConfigDict, ValidationError

from job_copilot.browser_prefill import run_prefill_demo
from job_copilot.export import job_export_row
from job_copilot.jobs import JobRepository, JobStatus
from job_copilot.profile import Profile, load_profile


class StatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: JobStatus
    submission_confirmed: bool = False


PrefillRunner = Callable[[Path], None]


def _dashboard_page_path() -> Path:
    return Path(__file__).resolve().parents[2] / "demo" / "dashboard.html"


def _wait_for_browser_close(page, _report) -> None:
    page.wait_for_event("close", timeout=0)


def _run_dashboard_prefill(profile_path: Path) -> None:
    profile = load_profile(profile_path)
    run_prefill_demo(profile, _wait_for_browser_close)


def _make_handler(
    repository: JobRepository,
    profile_path: Path,
    prefill_runner: PrefillRunner,
) -> type[BaseHTTPRequestHandler]:
    class DashboardHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parsed = urlsplit(self.path)
            path = parsed.path
            if path == "/":
                self._send_dashboard()
            elif path == "/api/jobs":
                self._send_jobs()
            elif path == "/api/summary":
                self._send_summary()
            elif path in {"/api/jobs/export.csv", "/api/jobs/export.json"}:
                self._send_export(path, parse_qs(parsed.query))
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})

        def do_POST(self) -> None:
            path = urlsplit(self.path).path
            if path.startswith("/api/jobs/") and path.endswith("/status"):
                self._update_status(path)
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

        def _send_jobs(self) -> None:
            try:
                jobs = [job.model_dump(mode="json") for job in repository.list()]
            except sqlite3.Error as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Jobs could not be loaded: {error}"},
                )
                return
            self._send_json(HTTPStatus.OK, {"jobs": jobs})

        def _send_summary(self) -> None:
            try:
                jobs = repository.list()
            except sqlite3.Error as error:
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
            except sqlite3.Error as error:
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

        def _update_status(self, path: str) -> None:
            job_id = self._job_id(path, "status")
            if job_id is None:
                return
            try:
                update = StatusUpdate.model_validate(self._read_json())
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
            except sqlite3.Error as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Job status could not be updated: {error}"},
                )
                return
            self._send_json(HTTPStatus.OK, {"job": job.model_dump(mode="json")})

        def _open_prefill(self, path: str) -> None:
            job_id = self._job_id(path, "prefill")
            if job_id is None:
                return
            try:
                if repository.get(job_id) is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Job not found."})
                    return
                prefill_runner(profile_path)
                job = repository.update_status(job_id, JobStatus.FILLED)
            except (OSError, ValueError, ValidationError, PlaywrightError) as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Local prefill failed: {error}"},
                )
                return
            except KeyError:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Job not found."})
                return
            except sqlite3.Error as error:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Job status could not be updated: {error}"},
                )
                return
            self._send_json(HTTPStatus.OK, {"job": job.model_dump(mode="json")})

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

        def _read_json(self) -> object:
            content_length = self.headers.get("Content-Length")
            if content_length is None:
                raise ValueError("A JSON request body is required.")
            try:
                length = int(content_length)
            except ValueError as error:
                raise ValueError("Invalid Content-Length header.") from error
            if length < 0 or length > 4096:
                raise ValueError("Request body must be no larger than 4096 bytes.")
            body = self.rfile.read(length)
            return json.loads(body)

        def _send_json(self, status: HTTPStatus, data: object) -> None:
            content = json.dumps(data).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(content)

    return DashboardHandler


def create_dashboard_server(
    repository: JobRepository,
    profile_path: str | Path,
    host: str = "127.0.0.1",
    port: int = 8765,
    prefill_runner: PrefillRunner = _run_dashboard_prefill,
) -> ThreadingHTTPServer:
    """Create a dashboard server; it binds to localhost unless explicitly changed."""

    return ThreadingHTTPServer(
        (host, port),
        _make_handler(repository, Path(profile_path), prefill_runner),
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Review locally stored jobs and open the local prefill demo."
    )
    parser.add_argument("--profile", default="profile.json")
    parser.add_argument("--database", default="jobs.sqlite3")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        repository = JobRepository(args.database)
        server = create_dashboard_server(
            repository,
            args.profile,
            args.host,
            args.port,
        )
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"Dashboard could not start: {error}", file=sys.stderr)
        return 1

    host, port = server.server_address[:2]
    print(f"Dashboard running at http://{host}:{port}/ (press Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDashboard stopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
