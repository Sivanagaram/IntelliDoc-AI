from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.dto import DocumentSummary
from app.contracts.enums import DocType, RiskLevel
from app.core.db import get_session
from app.core.errors import AppError
from app.core.ml import MLNotAvailable
from app.core.schemas import Schema
from app.core.security import CurrentUser, require_role
from app.modules.audit import service as audit
from app.modules.documents import service as docs
from app.modules.jobs import service as jobs_service
from app.modules.search import service

router = APIRouter(tags=["search"])


class SearchFilters(Schema):
    doc_types: list[DocType] | None = None
    risk_levels: list[RiskLevel] | None = None
    date_from: date | datetime | None = None
    date_to: date | datetime | None = None
    tags: list[str] | None = None
    document_ids: list[UUID] | None = None


class SearchRequest(Schema):
    query: str = Field(min_length=1, max_length=2000)
    mode: Literal["hybrid", "semantic", "keyword"] = "hybrid"
    k: int = Field(20, ge=1, le=100)
    filters: SearchFilters | None = None


class HitDocument(Schema):
    id: UUID
    filename: str
    doc_type: DocType | None
    risk_level: RiskLevel | None


class HitScores(Schema):
    dense: float
    keyword: float


class SearchHit(Schema):
    chunk_id: UUID
    document: HitDocument
    page_number: int
    snippet: str
    highlights: list[list[int]]
    bbox: list[float] | None
    score: float
    scores: HitScores


class SearchResponse(Schema):
    query: str
    took_ms: int
    results: list[SearchHit]


class SimilarItem(Schema):
    document: DocumentSummary
    score: float


class SimilarResponse(Schema):
    items: list[SimilarItem]


class ReindexIn(Schema):
    document_ids: list[UUID] | None = None


class ReindexOut(Schema):
    job_ids: list[UUID]


@router.post("/search", response_model=SearchResponse)
async def search(body: SearchRequest, user: CurrentUser = Depends(require_role("viewer")),
                 s: AsyncSession = Depends(get_session)) -> SearchResponse:
    fl = body.filters or SearchFilters()
    filters = service.Filters(doc_types=[d.value for d in fl.doc_types] if fl.doc_types else None,
                              risk_levels=[r.value for r in fl.risk_levels] if fl.risk_levels else None,
                              date_from=fl.date_from, date_to=fl.date_to, tags=fl.tags, document_ids=fl.document_ids)
    try:
        out = await service.search(s, user.org_id, body.query, body.mode, body.k, filters)
    except MLNotAvailable as exc:
        raise AppError("Semantic search unavailable: ML service not loaded", code="SEARCH_UNAVAILABLE",
                       status_code=503) from exc
    return SearchResponse(**out)


@router.get("/documents/{document_id}/similar", response_model=SimilarResponse)
async def similar(document_id: UUID, k: int = Query(5, ge=1, le=50),
                  user: CurrentUser = Depends(require_role("viewer")),
                  s: AsyncSession = Depends(get_session)) -> SimilarResponse:
    await docs.get_document(s, user.org_id, document_id)
    try:
        pairs = await service.similar_documents(s, user.org_id, document_id, k)
    except MLNotAvailable:
        pairs = []
    summaries = await docs.summaries_by_ids(s, user.org_id, [d for d, _ in pairs])
    return SimilarResponse(items=[SimilarItem(document=summaries[d], score=round(sc, 6))
                                  for d, sc in pairs if d in summaries])


@router.post("/search/reindex", response_model=ReindexOut, status_code=202)
async def reindex(body: ReindexIn | None = None, user: CurrentUser = Depends(require_role("admin")),
                  s: AsyncSession = Depends(get_session)) -> ReindexOut:
    params: dict[str, object] = {"o": user.org_id}
    sql = "SELECT id FROM documents WHERE org_id = :o AND deleted_at IS NULL AND page_count IS NOT NULL"
    if body and body.document_ids:
        sql += " AND id = ANY(:ids)"
        params["ids"] = list(body.document_ids)
    ids = list((await s.execute(text(sql), params)).scalars())
    job_ids = [await jobs_service.enqueue(s, user.org_id, d, ["embed_index"], requested_by=user.id, priority=8)
               for d in ids]
    await audit.log(s, user.org_id, "search.reindex", actor_id=user.id, metadata={"documents": len(ids)})
    await s.commit()
    return ReindexOut(job_ids=job_ids)
