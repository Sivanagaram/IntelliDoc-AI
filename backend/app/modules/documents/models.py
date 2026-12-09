from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, Numeric, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.contracts.enums import DocType, DocumentStatus, RiskLevel, pg_enum
from app.core.db import Base, CreatedAt, Timestamps, UUIDPk


class Document(UUIDPk, Timestamps, Base):
    __tablename__ = "documents"
    org_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"))
    uploaded_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    filename: Mapped[str] = mapped_column(Text)
    mime_type: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(Text)
    storage_key: Mapped[str] = mapped_column(Text)
    page_count: Mapped[int | None] = mapped_column(Integer)
    language: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(pg_enum(DocumentStatus, "document_status"), default="uploaded")
    doc_type: Mapped[str | None] = mapped_column(pg_enum(DocType, "doc_type"))
    risk_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    risk_level: Mapped[str | None] = mapped_column(pg_enum(RiskLevel, "risk_level"))
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    error_message: Mapped[str | None] = mapped_column(Text)
    full_text_tsv: Mapped[Any] = mapped_column(TSVECTOR, deferred=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DocumentPage(UUIDPk, CreatedAt, Base):
    __tablename__ = "document_pages"
    org_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True))
    document_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"))
    page_number: Mapped[int] = mapped_column(Integer)
    width_px: Mapped[int] = mapped_column(Integer)
    height_px: Mapped[int] = mapped_column(Integer)
    dpi: Mapped[int] = mapped_column(Integer, default=300)
    image_key: Mapped[str] = mapped_column(Text)
    has_text_layer: Mapped[bool] = mapped_column(Boolean, default=False)
    rotation_deg: Mapped[int] = mapped_column(Integer, default=0)
    text: Mapped[str | None] = mapped_column(Text)
    ocr_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    ocr_confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    ocr_engine: Mapped[str | None] = mapped_column(Text)
