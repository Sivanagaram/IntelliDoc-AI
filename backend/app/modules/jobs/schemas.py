from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from app.contracts.enums import JobStatus, StageKey
from app.core.schemas import Schema


class StageRun(Schema):
    stage: StageKey
    status: JobStatus
    progress_pct: int
    message: str | None
    started_at: datetime | None
    finished_at: datetime | None
    metrics: dict[str, Any]


class Job(Schema):
    id: UUID
    document_id: UUID
    status: JobStatus
    stages: list[StageRun]
    attempts: int
    error: str | None
    created_at: datetime
    finished_at: datetime | None
