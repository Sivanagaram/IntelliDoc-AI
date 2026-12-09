from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Integer, SmallInteger, Text, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.contracts.enums import JobStatus, StageKey, pg_enum
from app.core.db import Base, CreatedAt, UUIDPk


class ProcessingJob(UUIDPk, CreatedAt, Base):
    __tablename__ = "processing_jobs"
    org_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True))
    document_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(pg_enum(JobStatus, "job_status"), default="queued")
    stages: Mapped[list[str]] = mapped_column(ARRAY(pg_enum(StageKey, "stage_key")))
    priority: Mapped[int] = mapped_column(SmallInteger, default=5)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    locked_by: Mapped[str | None] = mapped_column(Text)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    error: Mapped[str | None] = mapped_column(Text)
    requested_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class JobStageRun(UUIDPk, Base):
    __tablename__ = "job_stage_runs"
    job_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("processing_jobs.id", ondelete="CASCADE"))
    stage: Mapped[str] = mapped_column(pg_enum(StageKey, "stage_key"))
    status: Mapped[str] = mapped_column(pg_enum(JobStatus, "job_status"))
    progress_pct: Mapped[int] = mapped_column(SmallInteger, default=0)
    message: Mapped[str | None] = mapped_column(Text)
    model_versions: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
