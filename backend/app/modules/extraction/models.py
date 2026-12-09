from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Boolean, Date, ForeignKey, Integer, Numeric, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.contracts.enums import DocType, pg_enum
from app.core.db import Base, CreatedAt, Timestamps, UUIDPk


class DocumentClassification(UUIDPk, CreatedAt, Base):
    __tablename__ = "document_classifications"
    org_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True))
    document_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"))
    doc_type: Mapped[str] = mapped_column(pg_enum(DocType, "doc_type"))
    confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3))
    probabilities: Mapped[dict[str, float]] = mapped_column(JSONB)
    model_name: Mapped[str] = mapped_column(Text)
    model_version: Mapped[str] = mapped_column(Text)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    is_manual: Mapped[bool] = mapped_column(Boolean, default=False)


class ExtractedEntity(UUIDPk, CreatedAt, Base):
    __tablename__ = "extracted_entities"
    org_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True))
    document_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"))
    page_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True),
                                                 ForeignKey("document_pages.id", ondelete="CASCADE"))
    label: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    normalized: Mapped[str | None] = mapped_column(Text)
    char_start: Mapped[int | None] = mapped_column(Integer)
    char_end: Mapped[int | None] = mapped_column(Integer)
    bbox: Mapped[list[Decimal] | None] = mapped_column(ARRAY(Numeric))
    confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3))
    is_pii: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(Text)


class ExtractedField(UUIDPk, Timestamps, Base):
    __tablename__ = "extracted_fields"
    org_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True))
    document_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"))
    page_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True),
                                                 ForeignKey("document_pages.id", ondelete="SET NULL"))
    field_key: Mapped[str] = mapped_column(Text)
    value_text: Mapped[str | None] = mapped_column(Text)
    value_number: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    value_date: Mapped[date | None] = mapped_column(Date)
    value_json: Mapped[Any] = mapped_column(JSONB)
    bbox: Mapped[list[Decimal] | None] = mapped_column(ARRAY(Numeric))
    confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3))
    is_manual: Mapped[bool] = mapped_column(Boolean, default=False)
