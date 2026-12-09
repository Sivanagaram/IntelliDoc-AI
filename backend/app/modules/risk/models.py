from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, Numeric, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.contracts.enums import DocType, FindingSource, FindingStatus, RiskLevel, pg_enum
from app.core.db import Base, CreatedAt, Timestamps, UUIDPk


class RiskRule(UUIDPk, Timestamps, Base):
    __tablename__ = "risk_rules"
    org_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True),
                                                ForeignKey("organizations.id", ondelete="CASCADE"))
    code: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text)
    applies_to: Mapped[list[str]] = mapped_column(ARRAY(pg_enum(DocType, "doc_type")))
    severity: Mapped[str] = mapped_column(pg_enum(RiskLevel, "risk_level"))
    weight: Mapped[Decimal] = mapped_column(Numeric(4, 2), default=Decimal("1.0"))
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class RiskAssessment(UUIDPk, CreatedAt, Base):
    __tablename__ = "risk_assessments"
    org_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True))
    document_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"))
    score: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    level: Mapped[str] = mapped_column(pg_enum(RiskLevel, "risk_level"))
    component_scores: Mapped[dict[str, Any]] = mapped_column(JSONB)
    model_versions: Mapped[dict[str, Any]] = mapped_column(JSONB)
    features: Mapped[dict[str, Any] | None] = mapped_column(JSONB)   # anomaly feature row (migration 0002)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)


class RiskFinding(UUIDPk, CreatedAt, Base):
    __tablename__ = "risk_findings"
    org_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True))
    assessment_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True),
                                                ForeignKey("risk_assessments.id", ondelete="CASCADE"))
    document_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"))
    rule_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("risk_rules.id", ondelete="SET NULL"))
    source: Mapped[str] = mapped_column(pg_enum(FindingSource, "finding_source"))
    code: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(pg_enum(RiskLevel, "risk_level"))
    score_contribution: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    explanation: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(pg_enum(FindingStatus, "finding_status"), default="open")
    status_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    status_note: Mapped[str | None] = mapped_column(Text)
    status_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
