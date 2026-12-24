from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class JobRequest(BaseModel):
    source_id: int
    kind: str
    target: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    priority: int = 100
    max_attempts: int = 5
    run_after: datetime | None = None
    delay: timedelta | None = None


class Job(BaseModel):
    id: int
    source_id: int
    kind: str
    target: str
    payload: dict[str, Any]
    priority: int
    status: JobStatus
    attempts: int
    max_attempts: int
    run_after: datetime
    locked_by: str | None = None
    error: str | None = None
    created_at: datetime | None = None
    finished_at: datetime | None = None
