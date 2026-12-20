"""Compatibility exports for the SQLAlchemy job model and repository."""

from job_copilot.models import Job, JobCreate, JobRepository, JobStatus

__all__ = ["Job", "JobCreate", "JobRepository", "JobStatus"]
