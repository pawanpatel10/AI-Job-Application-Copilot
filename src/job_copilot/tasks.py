"""In-process background task runner for long-running fetch and scoring jobs."""

from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from job_copilot.logging_config import get_logger, log_event

_LOGGER = get_logger("job_copilot.tasks")


@dataclass
class TaskRecord:
    task_id: str
    kind: str
    status: str = "queued"
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: datetime | None = None
    result: Any = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "kind": self.kind,
            "status": self.status,
            "created_at": self.created_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "result": self.result,
            "error": self.error,
        }


class BackgroundTaskManager:
    """Execute long-running operations off HTTP request threads."""

    def __init__(self, max_workers: int = 2) -> None:
        self._executor = ThreadPoolExecutor(max_workers=max_workers)
        self._lock = threading.Lock()
        self._tasks: dict[str, TaskRecord] = {}

    def submit(self, kind: str, fn: Callable[[], dict[str, Any]]) -> TaskRecord:
        task_id = uuid.uuid4().hex
        record = TaskRecord(task_id=task_id, kind=kind, status="queued")
        with self._lock:
            self._tasks[task_id] = record
        self._executor.submit(self._run, task_id, fn)
        log_event(_LOGGER, "task_queued", task_id=task_id, kind=kind)
        return record

    def _run(self, task_id: str, fn: Callable[[], dict[str, Any]]) -> None:
        with self._lock:
            record = self._tasks[task_id]
            record.status = "running"
        try:
            result = fn()
            with self._lock:
                record.status = "completed"
                record.result = result
                record.completed_at = datetime.now(timezone.utc)
            log_event(_LOGGER, "task_completed", task_id=task_id, kind=record.kind)
        except Exception as error:
            with self._lock:
                record.status = "failed"
                record.error = str(error)
                record.completed_at = datetime.now(timezone.utc)
            log_event(_LOGGER, "task_failed", task_id=task_id, kind=record.kind, error=str(error))

    def get(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            record = self._tasks.get(task_id)
            return record.to_dict() if record is not None else None

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False)
