from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import Field

from app.contracts.dto import DocumentSummary, SummaryOut
from app.contracts.enums import StageKey
from app.core.schemas import Schema
from app.modules.jobs.schemas import Job


class UploadResult(Schema):
    document_id: UUID | None
    filename: str
    status: Literal["queued", "duplicate", "rejected"]
    job_id: UUID | None = None
    duplicate_of: UUID | None = None
    error: str | None = None


class UploadResponse(Schema):
    items: list[UploadResult]


class DocumentDetail(DocumentSummary):
    size_bytes: int
    sha256: str
    language: str | None
    error_message: str | None
    latest_job: Job | None
    summary: SummaryOut | None


class DocumentPatch(Schema):
    tags: list[str] | None = None
    filename: str | None = Field(None, min_length=1, max_length=255)


class PageInfo(Schema):
    page_number: int
    width_px: int
    height_px: int
    has_text_layer: bool
    ocr_confidence: float | None


class ReprocessIn(Schema):
    stages: list[StageKey] | None = None
