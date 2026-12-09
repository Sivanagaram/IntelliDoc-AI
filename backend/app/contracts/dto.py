"""Cross-module read models (API shapes reused by several modules)."""
from __future__ import annotations

from datetime import datetime
from uuid import UUID

from app.contracts.enums import DocType, DocumentStatus, RiskLevel
from app.core.schemas import Schema


class UserRef(Schema):
    id: UUID
    full_name: str


class DocumentSummary(Schema):
    id: UUID
    filename: str
    mime_type: str
    page_count: int | None
    status: DocumentStatus
    doc_type: DocType | None
    classification_confidence: float | None
    risk_score: float | None
    risk_level: RiskLevel | None
    open_findings: int
    tags: list[str]
    uploaded_by: UserRef | None
    created_at: datetime
    processed_at: datetime | None


class SummaryOut(Schema):
    kind: str
    content: str
    key_points: list[str]
    provider: str
    model: str
    created_at: datetime
