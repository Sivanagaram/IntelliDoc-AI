from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.contracts.enums import ModelTask, pg_enum
from app.core.db import Base, CreatedAt, UUIDPk


class MLModel(UUIDPk, CreatedAt, Base):
    __tablename__ = "ml_models"
    name: Mapped[str] = mapped_column(Text)
    task: Mapped[str] = mapped_column(pg_enum(ModelTask, "model_task"))
    version: Mapped[str] = mapped_column(Text)
    framework: Mapped[str] = mapped_column(Text)
    artifact_uri: Mapped[str] = mapped_column(Text)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    training_data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    activated_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
