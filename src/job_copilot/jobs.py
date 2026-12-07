"""Job models and SQLite persistence."""

from __future__ import annotations

import json
import sqlite3
from enum import StrEnum
from pathlib import Path
from typing import Iterable

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class JobStatus(StrEnum):
    PENDING_REVIEW = "PENDING_REVIEW"
    FILLED = "FILLED"
    APPLIED = "APPLIED"


class JobCreate(BaseModel):
    """A normalized job discovered from a future ingestion source."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    company: str = Field(min_length=1)
    url: HttpUrl
    description: str = Field(min_length=1)
    location: str | None = None
    work_mode: str | None = None
    fit_score: int | None = Field(default=None, ge=0, le=100)
    missing_skills: list[str] = Field(default_factory=list)


class Job(JobCreate):
    """A job as persisted in SQLite."""

    id: int = Field(gt=0)
    status: JobStatus = JobStatus.PENDING_REVIEW


class JobRepository:
    """Store and retrieve jobs with the local SQLite database."""

    def __init__(self, database_path: str | Path) -> None:
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize_schema()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize_schema(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    company TEXT NOT NULL,
                    url TEXT NOT NULL UNIQUE,
                    description TEXT NOT NULL,
                    location TEXT,
                    work_mode TEXT,
                    fit_score INTEGER CHECK (fit_score IS NULL OR fit_score BETWEEN 0 AND 100),
                    missing_skills TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL CHECK (
                        status IN ('PENDING_REVIEW', 'FILLED', 'APPLIED')
                    )
                )
                """
            )

    def add(self, job: JobCreate) -> Job:
        try:
            with self._connect() as connection:
                cursor = connection.execute(
                    """
                    INSERT INTO jobs (
                        title, company, url, description, location,
                        work_mode, fit_score, missing_skills, status
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        job.title,
                        job.company,
                        str(job.url),
                        job.description,
                        job.location,
                        job.work_mode,
                        job.fit_score,
                        json.dumps(job.missing_skills),
                        JobStatus.PENDING_REVIEW.value,
                    ),
                )
                return self._get_by_id(connection, cursor.lastrowid)
        except sqlite3.IntegrityError as error:
            raise ValueError(f"A job with URL {job.url} already exists.") from error

    def get(self, job_id: int) -> Job | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM jobs WHERE id = ?",
                (job_id,),
            ).fetchone()
            if row is None:
                return None
            return self._row_to_job(row, json.loads(row["missing_skills"]))

    def contains_url(self, url: str) -> bool:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM jobs WHERE url = ?",
                (url,),
            ).fetchone()
            return row is not None

    def update_fit(
        self, job_id: int, fit_score: int, missing_skills: list[str]
    ) -> Job:
        if not 0 <= fit_score <= 100:
            raise ValueError("Fit score must be between 0 and 100.")

        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE jobs SET fit_score = ?, missing_skills = ? WHERE id = ?",
                (fit_score, json.dumps(missing_skills), job_id),
            )
            if cursor.rowcount == 0:
                raise KeyError(f"No job exists with id {job_id}.")
            return self._get_by_id(connection, job_id)

    def list(self, status: JobStatus | None = None) -> list[Job]:
        query = "SELECT * FROM jobs"
        parameters: tuple[object, ...] = ()

        if status is not None:
            query += " WHERE status = ?"
            parameters = (status.value,)

        query += " ORDER BY id DESC"

        jobs: list[Job] = []
        with self._connect() as connection:
            rows: Iterable[sqlite3.Row] = connection.execute(query, parameters).fetchall()
            for row in rows:
                jobs.append(self._row_to_job(row, json.loads(row["missing_skills"])))
        return jobs

    def update_status(self, job_id: int, status: JobStatus) -> Job:
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE jobs SET status = ? WHERE id = ?",
                (status.value, job_id),
            )
            if cursor.rowcount == 0:
                raise KeyError(f"No job exists with id {job_id}.")
            return self._get_by_id(connection, job_id)

    def _get_by_id(
        self, connection: sqlite3.Connection, job_id: int | None
    ) -> Job:
        if job_id is None:
            raise ValueError("SQLite did not return a job id.")

        row = connection.execute(
            "SELECT * FROM jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"No job exists with id {job_id}.")
        return self._row_to_job(row, json.loads(row["missing_skills"]))

    @staticmethod
    def _row_to_job(row: sqlite3.Row, missing_skills: list[str]) -> Job:
        return Job(
            id=row["id"],
            title=row["title"],
            company=row["company"],
            url=row["url"],
            description=row["description"],
            location=row["location"],
            work_mode=row["work_mode"],
            fit_score=row["fit_score"],
            missing_skills=missing_skills,
            status=JobStatus(row["status"]),
        )
