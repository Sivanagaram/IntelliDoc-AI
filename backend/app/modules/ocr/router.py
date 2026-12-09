from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.errors import NotFound
from app.core.schemas import Schema, f
from app.core.security import CurrentUser, require_role
from app.modules.documents import service as docs

router = APIRouter(prefix="/documents", tags=["ocr"])


class PageOCR(Schema):
    page_number: int
    engine: str | None
    confidence: float | None
    blocks: list[dict[str, Any]]


class PageText(Schema):
    page_number: int
    text: str


class DocumentTextOut(Schema):
    pages: list[PageText]


@router.get("/{document_id}/pages/{page_number}/ocr", response_model=PageOCR)
async def page_ocr(document_id: UUID, page_number: int, user: CurrentUser = Depends(require_role("viewer")),
                   s: AsyncSession = Depends(get_session)) -> PageOCR:
    await docs.get_document(s, user.org_id, document_id)
    p = await docs.get_page(s, user.org_id, document_id, page_number)
    if p.ocr_json is None:
        raise NotFound("Page has not been OCR'd yet", code="OCR_NOT_FOUND")
    return PageOCR(page_number=p.page_number, engine=p.ocr_engine, confidence=f(p.ocr_confidence),
                   blocks=list(p.ocr_json.get("blocks", [])))


@router.get("/{document_id}/text", response_model=DocumentTextOut)
async def document_text(document_id: UUID, user: CurrentUser = Depends(require_role("viewer")),
                        s: AsyncSession = Depends(get_session)) -> DocumentTextOut:
    await docs.get_document(s, user.org_id, document_id)
    pages = await docs.get_pages(s, user.org_id, document_id)
    return DocumentTextOut(pages=[PageText(page_number=p.page_number, text=p.text or "") for p in pages])
