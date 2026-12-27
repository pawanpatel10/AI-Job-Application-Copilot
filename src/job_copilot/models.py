"""SQLAlchemy job records, validated data transfer models, and lifecycle rules."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, HttpUrl
from sqlalchemy import (
    JSON,
    DateTime,
    Enum as SqlEnum,
    Index,
    Integer,
    String,
    Text,
    URL,
    create_engine,
    inspect,
    select,
    text,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column


class JobStatus(str, Enum):
    DISCOVERED = "DISCOVERED"
    SCORED = "SCORED"
    QUEUED = "QUEUED"
    REJECTED = "REJECTED"
    FILLED = "FILLED"
    APPLIED = "APPLIED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"

    PENDING_REVIEW = "DISCOVERED"


ALLOWED_STATUS_TRANSITIONS: dict[JobStatus, frozenset[JobStatus]] = {
    JobStatus.DISCOVERED: frozenset(
        {JobStatus.SCORED, JobStatus.FAILED, JobStatus.SKIPPED}
    ),
    JobStatus.SCORED: frozenset(
        {JobStatus.QUEUED, JobStatus.REJECTED, JobStatus.FAILED}
    ),
    JobStatus.QUEUED: frozenset(
        {JobStatus.FILLED, JobStatus.FAILED, JobStatus.SKIPPED}
    ),
    JobStatus.REJECTED: frozenset(),
    JobStatus.FILLED: frozenset({JobStatus.APPLIED, JobStatus.FAILED}),
    JobStatus.APPLIED: frozenset(),
    JobStatus.FAILED: frozenset({JobStatus.DISCOVERED, JobStatus.SKIPPED}),
    JobStatus.SKIPPED: frozenset(),
}


class Base(DeclarativeBase):
    pass


class JobRecord(Base):
    __tablename__ = "job_records"
    __table_args__ = (
        Index("ix_job_records_status_fit_score", "status", "fit_score"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_url: Mapped[str] = mapped_column(String(2048), unique=True, nullable=False)
    company_name: Mapped[str] = mapped_column(String(300), nullable=False)
    job_title: Mapped[str] = mapped_column(String(500), nullable=False)
    location: Mapped[str | None] = mapped_column(String(300))
    work_mode: Mapped[str | None] = mapped_column(String(100))
    salary_info: Mapped[str | None] = mapped_column(String(300))
    job_description: Mapped[str] = mapped_column(Text, nullable=False)
    fit_score: Mapped[int | None] = mapped_column(Integer)
    matching_skills: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    missing_skills: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    preference_mismatches: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False,
    )
    tailored_summary: Mapped[str | None] = mapped_column(Text)
    tailored_cover_note: Mapped[str | None] = mapped_column(Text)
    model_name: Mapped[str | None] = mapped_column(String(200))
    prompt_version: Mapped[str | None] = mapped_column(String(50))
    scored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[JobStatus] = mapped_column(
        SqlEnum(
            JobStatus,
            values_callable=lambda statuses: [status.value for status in statuses],
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
        ),
        default=JobStatus.DISCOVERED,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class JobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    job_url: HttpUrl = Field(validation_alias=AliasChoices("job_url", "url"))
    company_name: str = Field(
        min_length=1,
        validation_alias=AliasChoices("company_name", "company"),
    )
    job_title: str = Field(
        min_length=1,
        validation_alias=AliasChoices("job_title", "title"),
    )
    job_description: str = Field(
        min_length=1,
        validation_alias=AliasChoices("job_description", "description"),
    )
    location: str | None = None
    work_mode: str | None = None
    salary_info: str | None = None
    fit_score: int | None = Field(default=None, ge=0, le=100)
    matching_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    preference_mismatches: list[str] = Field(default_factory=list)
    tailored_summary: str | None = None
    tailored_cover_note: str | None = None

    @property
    def url(self) -> HttpUrl:
        return self.job_url

    @property
    def company(self) -> str:
        return self.company_name

    @property
    def title(self) -> str:
        return self.job_title

    @property
    def description(self) -> str:
        return self.job_description


class Job(JobCreate):
    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
        from_attributes=True,
    )

    id: int = Field(gt=0)
    status: JobStatus = JobStatus.DISCOVERED
    created_at: datetime | None = None
    model_name: str | None = None
    prompt_version: str | None = None
    scored_at: datetime | None = None
    latency_ms: int | None = None


class JobRepository:
    """Persist jobs in SQLAlchemy-backed SQLite storage."""

    def __init__(self, database_path: str | Path) -> None:
        raw_path = str(database_path)
        if raw_path.startswith("sqlite:"):
            database_url = raw_path
        else:
            path = Path(database_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            database_url = URL.create("sqlite", database=str(path.resolve()))

        connect_args: dict[str, Any] = {}
        backend_name = (
            database_url.get_backend_name()
            if isinstance(database_url, URL)
            else database_url.split(":", maxsplit=1)[0]
        )
        if backend_name == "sqlite":
            connect_args["check_same_thread"] = False
        self.engine = create_engine(database_url, connect_args=connect_args)
        Base.metadata.create_all(self.engine)
        self._migrate_preference_mismatches()
        self._migrate_audit_columns()
        self._migrate_legacy_jobs()

    def add(self, job: JobCreate) -> Job:
        record = JobRecord(
            job_url=str(job.job_url),
            company_name=job.company_name,
            job_title=job.job_title,
            job_description=job.job_description,
            location=job.location,
            work_mode=job.work_mode,
            salary_info=job.salary_info,
            fit_score=job.fit_score,
            matching_skills=job.matching_skills,
            missing_skills=job.missing_skills,
            preference_mismatches=job.preference_mismatches,
            tailored_summary=job.tailored_summary,
            tailored_cover_note=job.tailored_cover_note,
            status=JobStatus.DISCOVERED,
        )
        try:
            with Session(self.engine) as session, session.begin():
                session.add(record)
                session.flush()
                return Job.model_validate(record)
        except IntegrityError as error:
            raise ValueError(f"A job with URL {job.job_url} already exists.") from error

    def get(self, job_id: int) -> Job | None:
        with Session(self.engine) as session:
            record = session.get(JobRecord, job_id)
            return Job.model_validate(record) if record is not None else None

    def contains_url(self, url: str) -> bool:
        with Session(self.engine) as session:
            return (
                session.scalar(
                    select(JobRecord.id).where(JobRecord.job_url == url)
                )
                is not None
            )

    def list(
        self,
        status: JobStatus | None = None,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[Job]:
        statement = select(JobRecord)
        if status is not None:
            statement = statement.where(JobRecord.status == status)
        statement = statement.order_by(
            JobRecord.fit_score.desc().nullslast(),
            JobRecord.created_at.desc(),
        )
        if offset > 0:
            statement = statement.offset(offset)
        if limit is not None:
            statement = statement.limit(limit)
        with Session(self.engine) as session:
            return [
                Job.model_validate(record)
                for record in session.scalars(statement).all()
            ]

    def update_fit(
        self,
        job_id: int,
        fit_score: int,
        missing_skills: list[str],
        matching_skills: list[str] | None = None,
        tailored_summary: str | None = None,
        tailored_cover_note: str | None = None,
    ) -> Job:
        if not 0 <= fit_score <= 100:
            raise ValueError("Fit score must be between 0 and 100.")
        with Session(self.engine) as session, session.begin():
            record = self._get_record(session, job_id)
            record.fit_score = fit_score
            record.missing_skills = missing_skills
            if matching_skills is not None:
                record.matching_skills = matching_skills
            if tailored_summary is not None:
                record.tailored_summary = tailored_summary
            if tailored_cover_note is not None:
                record.tailored_cover_note = tailored_cover_note
            session.flush()
            return Job.model_validate(record)

    def save_evaluation(
        self,
        job_id: int,
        *,
        fit_score: int,
        matching_skills: list[str],
        missing_skills: list[str],
        tailored_summary: str,
        tailored_cover_note: str,
        should_apply: bool,
        preference_mismatches: list[str] | None = None,
        model_name: str | None = None,
        prompt_version: str | None = None,
        scored_at: datetime | None = None,
        latency_ms: int | None = None,
    ) -> Job:
        if not 0 <= fit_score <= 100:
            raise ValueError("Fit score must be between 0 and 100.")
        with Session(self.engine) as session, session.begin():
            record = self._get_record(session, job_id)
            if record.status not in {JobStatus.DISCOVERED, JobStatus.SCORED}:
                raise ValueError(
                    f"Cannot score a job in {record.status.value} status."
                )
            record.fit_score = fit_score
            record.matching_skills = matching_skills
            record.missing_skills = missing_skills
            record.preference_mismatches = preference_mismatches or []
            record.tailored_summary = tailored_summary
            record.tailored_cover_note = tailored_cover_note
            record.model_name = model_name
            record.prompt_version = prompt_version
            record.scored_at = scored_at
            record.latency_ms = latency_ms
            record.status = JobStatus.SCORED
            session.flush()
        return self.update_status(
            job_id,
            JobStatus.QUEUED if should_apply else JobStatus.REJECTED,
        )

    def update_status(self, job_id: int, status: JobStatus) -> Job:
        if status == JobStatus.FILLED:
            raise ValueError("Only completed browser autofill can mark a job FILLED.")
        return self._transition_status(job_id, status)

    def mark_filled(self, job_id: int) -> Job:
        """Mark a queued job filled after the browser autofill step completes."""

        return self._transition_status(job_id, JobStatus.FILLED)

    def _transition_status(self, job_id: int, status: JobStatus) -> Job:
        with Session(self.engine) as session, session.begin():
            record = self._get_record(session, job_id)
            if status not in ALLOWED_STATUS_TRANSITIONS[record.status]:
                raise ValueError(
                    f"Cannot transition a job from {record.status.value} "
                    f"to {status.value}."
                )
            record.status = status
            session.flush()
            return Job.model_validate(record)

    @staticmethod
    def _get_record(session: Session, job_id: int) -> JobRecord:
        record = session.get(JobRecord, job_id)
        if record is None:
            raise KeyError(f"No job exists with id {job_id}.")
        return record

    def _migrate_legacy_jobs(self) -> None:
        inspector = inspect(self.engine)
        if not inspector.has_table("jobs"):
            return
        required_columns = {
            "id",
            "title",
            "company",
            "url",
            "description",
            "status",
        }
        legacy_columns = {column["name"] for column in inspector.get_columns("jobs")}
        if not required_columns.issubset(legacy_columns):
            return

        with self.engine.begin() as connection:
            rows = connection.execute(text("SELECT * FROM jobs")).mappings()
            for row in rows:
                job_url = row["url"]
                if connection.scalar(
                    select(JobRecord.id).where(JobRecord.job_url == job_url)
                ):
                    continue
                old_status = row["status"]
                fit_score = row["fit_score"] if "fit_score" in row else None
                if old_status == "FILLED":
                    status = JobStatus.FILLED
                elif old_status == "APPLIED":
                    status = JobStatus.APPLIED
                else:
                    status = (
                        JobStatus.SCORED if fit_score is not None
                        else JobStatus.DISCOVERED
                    )

                raw_missing = row["missing_skills"] if "missing_skills" in row else "[]"
                try:
                    missing_skills = json.loads(raw_missing or "[]")
                except (TypeError, json.JSONDecodeError):
                    missing_skills = []

                connection.execute(
                    JobRecord.__table__.insert().values(
                        id=row["id"],
                        job_url=job_url,
                        company_name=row["company"],
                        job_title=row["title"],
                        job_description=row["description"],
                        location=row["location"] if "location" in row else None,
                        work_mode=row["work_mode"] if "work_mode" in row else None,
                        salary_info=None,
                        fit_score=fit_score,
                        matching_skills=[],
                        missing_skills=missing_skills,
                        preference_mismatches=[],
                        tailored_summary=None,
                        tailored_cover_note=None,
                        status=status.value,
                        created_at=datetime.now(timezone.utc),
                    )
                )

    def _migrate_preference_mismatches(self) -> None:
        inspector = inspect(self.engine)
        if not inspector.has_table("job_records"):
            return
        columns = {
            column["name"] for column in inspector.get_columns("job_records")
        }
        if "preference_mismatches" in columns:
            return
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "ALTER TABLE job_records ADD COLUMN "
                    "preference_mismatches JSON NOT NULL DEFAULT '[]'"
                )
            )

    def _migrate_audit_columns(self) -> None:
        inspector = inspect(self.engine)
        if not inspector.has_table("job_records"):
            return
        columns = {
            column["name"] for column in inspector.get_columns("job_records")
        }
        additions = {
            "model_name": "VARCHAR(200)",
            "prompt_version": "VARCHAR(50)",
            "scored_at": "DATETIME",
            "latency_ms": "INTEGER",
        }
        missing = [
            (col, ddl) for col, ddl in additions.items() if col not in columns
        ]
        if not missing:
            return
        with self.engine.begin() as connection:
            for col, ddl in missing:
                connection.execute(
                    text(f"ALTER TABLE job_records ADD COLUMN {col} {ddl}")
                )
