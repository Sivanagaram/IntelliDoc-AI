from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.contracts.enums import CorrectionTarget, pg_enum
from app.core.db import Base, CreatedAt, UUIDPk


class ReviewCorrection(UUIDPk, CreatedAt, Base):
    __tablename__ = "review_corrections"
    org_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True))
    document_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"))
    target_type: Mapped[str] = mapped_column(pg_enum(CorrectionTarget, "correction_target"))
    target_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    old_value: Mapped[Any] = mapped_column(JSONB)
    new_value: Mapped[Any] = mapped_column(JSONB)
    reviewer_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    exported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
