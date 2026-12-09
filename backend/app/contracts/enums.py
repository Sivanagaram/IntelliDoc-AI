"""Enums mirrored from the Postgres ENUM types in migration 0001."""
from __future__ import annotations

from enum import StrEnum

from sqlalchemy.dialects.postgresql import ENUM


class Role(StrEnum):
    admin = "admin"
    analyst = "analyst"
    reviewer = "reviewer"
    viewer = "viewer"


ROLE_RANK = {Role.viewer: 0, Role.reviewer: 1, Role.analyst: 2, Role.admin: 3}


class DocumentStatus(StrEnum):
    uploaded = "uploaded"
    queued = "queued"
    processing = "processing"
    needs_review = "needs_review"
    completed = "completed"
    failed = "failed"


class DocType(StrEnum):
    invoice = "invoice"
    contract = "contract"
    bank_statement = "bank_statement"
    id_document = "id_document"
    purchase_order = "purchase_order"
    insurance_claim = "insurance_claim"
    receipt = "receipt"
    letter = "letter"
    other = "other"


class JobStatus(StrEnum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    cancelled = "cancelled"


class StageKey(StrEnum):
    preprocess = "preprocess"
    ocr = "ocr"
    classify = "classify"
    extract = "extract"
    embed_index = "embed_index"
    risk = "risk"
    summarize = "summarize"


STAGE_ORDER: tuple[StageKey, ...] = tuple(StageKey)


class RiskLevel(StrEnum):
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


class FindingSource(StrEnum):
    rule = "rule"
    anomaly_model = "anomaly_model"
    text_model = "text_model"
    llm = "llm"


class FindingStatus(StrEnum):
    open = "open"
    confirmed = "confirmed"
    dismissed = "dismissed"


class ChatRole(StrEnum):
    user = "user"
    assistant = "assistant"
    system = "system"


class CorrectionTarget(StrEnum):
    classification = "classification"
    field = "field"
    entity = "entity"
    risk_finding = "risk_finding"


class ModelTask(StrEnum):
    classifier = "classifier"
    ner = "ner"
    anomaly = "anomaly"
    text_risk = "text_risk"
    embedding = "embedding"
    ocr = "ocr"


def pg_enum(enum_cls: type[StrEnum], name: str) -> ENUM:
    """SQLAlchemy column type bound to an existing Postgres ENUM (created by the migration)."""
    return ENUM(*[e.value for e in enum_cls], name=name, create_type=False)


PG_ENUMS: dict[str, type[StrEnum]] = {
    "user_role": Role, "document_status": DocumentStatus, "doc_type": DocType, "job_status": JobStatus,
    "stage_key": StageKey, "risk_level": RiskLevel, "finding_source": FindingSource,
    "finding_status": FindingStatus, "chat_role": ChatRole, "correction_target": CorrectionTarget,
    "model_task": ModelTask,
}
