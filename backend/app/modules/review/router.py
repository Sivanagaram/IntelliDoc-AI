from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.dto import DocumentSummary
from app.contracts.enums import CorrectionTarget
from app.core.db import get_session
from app.core.errors import NotFound, ValidationFailed
from app.core.pagination import Page, clamp_limit, decode_cursor, encode_cursor
from app.core.schemas import Schema
from app.core.security import CurrentUser, require_role, utcnow
from app.core.storage import get_storage
from app.modules.audit import service as audit
from app.modules.documents import service as docs
from app.modules.documents.models import Document
from app.modules.documents.router import build_detail
from app.modules.documents.schemas import DocumentDetail
from app.modules.extraction import service as ex
from app.modules.review import service
from app.modules.users import service as users_service

router = APIRouter(tags=["review"])

Reason = Literal["low_class_conf", "low_field_conf", "critical_risk"]


class ReviewItem(Schema):
    document: DocumentSummary
    reasons: list[Reason]


class ExportIn(Schema):
    target_types: list[CorrectionTarget]
    since: datetime | None = None


class ExportOut(Schema):
    export_id: str
    counts: dict[str, int]
    download_url: str


@router.get("/review/queue", response_model=Page[ReviewItem])
async def review_queue(reason: Reason | None = None, limit: int = 25, cursor: str | None = None,
                       user: CurrentUser = Depends(require_role("reviewer")),
                       s: AsyncSession = Depends(get_session)) -> Page[ReviewItem]:
    lim = clamp_limit(limit)
    offset = decode_cursor(cursor, f"review:{reason}")
    threshold = float((await users_service.get_org_settings(s, user.org_id)).get("review_threshold", 0.7))
    stmt = (docs.summary_select(user.org_id).where(Document.status == "needs_review")
            .order_by(Document.risk_score.desc().nulls_last(), Document.created_at.asc(), Document.id))
    rows = (await s.execute(stmt)).all()
    items: list[ReviewItem] = []
    for r in rows:
        reasons = await ex.review_reasons(s, user.org_id, r[0].id, threshold)
        if reason and reason not in reasons:
            continue
        items.append(ReviewItem(document=docs.summary_from_row(r), reasons=reasons))
    total = len(items)
    page = items[offset:offset + lim]
    nxt = encode_cursor(offset + lim, f"review:{reason}") if offset + lim < total else None
    return Page[ReviewItem](items=page, next_cursor=nxt, total=total)


@router.post("/documents/{document_id}/review/complete", response_model=DocumentDetail)
async def complete_review(document_id: UUID, user: CurrentUser = Depends(require_role("reviewer")),
                          s: AsyncSession = Depends(get_session)) -> DocumentDetail:
    doc = await docs.get_document(s, user.org_id, document_id)
    if doc.status in ("queued", "processing"):
        raise ValidationFailed("Document is still processing", code="REVIEW_DOCUMENT_BUSY")
    old = doc.status
    doc.status = "completed"
    doc.updated_at = utcnow()
    await audit.log(s, user.org_id, "review.complete", actor_id=user.id, target_type="document",
                    target_id=document_id, metadata={"previous_status": old})
    await s.commit()
    return await build_detail(s, user.org_id, document_id)


@router.post("/review/exports", response_model=ExportOut, status_code=201)
async def create_export(body: ExportIn, user: CurrentUser = Depends(require_role("admin")),
                        s: AsyncSession = Depends(get_session)) -> ExportOut:
    if not body.target_types:
        raise ValidationFailed("target_types must not be empty")
    out = await service.create_export(s, user.org_id, [t.value for t in body.target_types], body.since)
    await audit.log(s, user.org_id, "review.export", actor_id=user.id, metadata=out)
    await s.commit()
    return ExportOut(**out)


@router.get("/review/exports/{export_id}")
async def download_export(export_id: str, user: CurrentUser = Depends(require_role("admin"))) -> Response:
    if not export_id.replace("-", "").replace("T", "").isalnum():
        raise NotFound("Export not found")
    key = service.export_key(user.org_id, export_id)
    storage = get_storage()
    if not storage.exists(key):
        raise NotFound("Export not found", code="EXPORT_NOT_FOUND")
    return Response(storage.get(key), media_type="application/x-ndjson",
                    headers={"Content-Disposition": f'attachment; filename="{export_id}.jsonl"'})
