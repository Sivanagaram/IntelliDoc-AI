"""Hybrid retrieval (FAISS dense via MLService + Postgres ts_rank_cd keyword, fused with RRF k=60),
the Retriever used by chat, similar-document and near-duplicate lookups."""
from __future__ import annotations

import io
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any
from uuid import UUID

import numpy as np
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ml import MLNotAvailable, get_ml, run_ml
from app.core.schemas import bbox_out

log = structlog.get_logger("search")
RRF_K = 60
CANDIDATES = 50
WORD_RE = re.compile(r"\w+", re.UNICODE)


# --------------------------------------------------------------------------- document vectors (mean of chunk vectors)
def doc_vector_key(org_id: UUID, document_id: UUID) -> str:
    return f"{org_id}/vectors/{document_id}.npy"


def save_doc_vector(storage: Any, org_id: UUID, document_id: UUID, vectors: np.ndarray) -> None:
    v = vectors.mean(axis=0).astype(np.float32)
    n = float(np.linalg.norm(v))
    if n > 0:
        v = v / n
    buf = io.BytesIO()
    np.save(buf, v)
    storage.put(doc_vector_key(org_id, document_id), buf.getvalue())


def delete_doc_vector(storage: Any, org_id: UUID, document_id: UUID) -> None:
    storage.delete(doc_vector_key(org_id, document_id))


def load_doc_vector(storage: Any, org_id: UUID, document_id: UUID) -> np.ndarray | None:
    key = doc_vector_key(org_id, document_id)
    if not storage.exists(key):
        return None
    return np.load(io.BytesIO(storage.get(key)))


# --------------------------------------------------------------------------- filters
@dataclass
class Filters:
    doc_types: list[str] | None = None
    risk_levels: list[str] | None = None
    date_from: date | datetime | None = None
    date_to: date | datetime | None = None
    tags: list[str] | None = None
    document_ids: list[UUID] | None = None

    def active(self) -> bool:
        return any([self.doc_types, self.risk_levels, self.date_from, self.date_to, self.tags,
                    self.document_ids is not None])

    def sql(self, params: dict[str, Any]) -> str:
        parts = []
        if self.doc_types:
            parts.append("d.doc_type::text = ANY(:f_dt)")
            params["f_dt"] = list(self.doc_types)
        if self.risk_levels:
            parts.append("d.risk_level::text = ANY(:f_rl)")
            params["f_rl"] = list(self.risk_levels)
        if self.date_from:
            parts.append("d.created_at >= :f_from")
            params["f_from"] = _as_dt(self.date_from)
        if self.date_to:
            parts.append("d.created_at <= :f_to")
            params["f_to"] = _as_dt(self.date_to, end=True)
        if self.tags:
            parts.append("d.tags && CAST(:f_tags AS text[])")
            params["f_tags"] = list(self.tags)
        if self.document_ids is not None:
            parts.append("d.id = ANY(:f_ids)")
            params["f_ids"] = list(self.document_ids)
        return "".join(f" AND {p}" for p in parts)


def _as_dt(v: date | datetime, end: bool = False) -> datetime:
    if isinstance(v, datetime):
        return v
    from datetime import UTC
    from datetime import time as dtime

    return datetime.combine(v, dtime.max if end else dtime.min, tzinfo=UTC)


# --------------------------------------------------------------------------- helpers
def query_terms(query: str) -> list[str]:
    seen: list[str] = []
    for w in WORD_RE.findall(query.lower()):
        if len(w) >= 2 and w not in seen:
            seen.append(w)
    return seen[:32]


def make_snippet(chunk_text: str, terms: list[str], width: int = 320) -> tuple[str, list[list[int]]]:
    lower = chunk_text.lower()
    start = 0
    if len(chunk_text) > width:
        first = min((m.start() for t in terms for m in [re.search(rf"\b{re.escape(t)}\b", lower)] if m), default=0)
        start = max(0, first - width // 4)
        # snap to a word boundary
        while 0 < start < len(chunk_text) and not chunk_text[start - 1].isspace():
            start -= 1
    snippet = chunk_text[start:start + width]
    sl = snippet.lower()
    spans: list[list[int]] = []
    for t in terms:
        for m in re.finditer(rf"\b{re.escape(t)}\b", sl):
            spans.append([m.start(), m.end()])
    spans.sort()
    merged: list[list[int]] = []
    for sp in spans:
        if merged and sp[0] <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], sp[1])
        else:
            merged.append(sp)
    return snippet, merged


async def allowed_faiss_ids(s: AsyncSession, org_id: UUID, filters: Filters,
                            exclude_document_id: UUID | None = None) -> set[int]:
    params: dict[str, Any] = {"o": org_id}
    sql = ("SELECT c.faiss_id FROM document_chunks c JOIN documents d ON d.id = c.document_id "
           "WHERE c.org_id = :o AND d.org_id = :o AND d.deleted_at IS NULL" + filters.sql(params))
    if exclude_document_id:
        sql += " AND d.id <> :ex"
        params["ex"] = exclude_document_id
    return {int(x) for x in (await s.execute(text(sql), params)).scalars()}


async def dense_candidates(s: AsyncSession, org_id: UUID, query: str, filters: Filters,
                           n: int = CANDIDATES) -> list[tuple[UUID, float]]:
    ml = get_ml()
    allow = await allowed_faiss_ids(s, org_id, filters) if filters.active() else None
    if allow is not None and not allow:
        return []
    qv = np.asarray(await run_ml(ml.embed, [query]), dtype=np.float32)
    if qv.ndim == 2:
        qv = qv[0]
    hits = await run_ml(ml.index_search, str(org_id), qv, n, allow)
    if not hits:
        return []
    score_by_fid = {int(fid): float(sc) for fid, sc in hits}
    params: dict[str, Any] = {"o": org_id, "fids": list(score_by_fid)}
    rows = (await s.execute(text(
        "SELECT c.id, c.faiss_id FROM document_chunks c JOIN documents d ON d.id = c.document_id "
        "WHERE c.org_id = :o AND d.deleted_at IS NULL AND c.faiss_id = ANY(:fids)" + filters.sql(params)),
        params)).all()
    out = [(cid, score_by_fid[int(fid)]) for cid, fid in rows]
    out.sort(key=lambda x: -x[1])
    return out


async def keyword_candidates(s: AsyncSession, org_id: UUID, query: str, filters: Filters,
                             n: int = CANDIDATES) -> list[tuple[UUID, float]]:
    terms = query_terms(query)
    if not terms:
        return []
    params: dict[str, Any] = {"o": org_id, "q": " | ".join(terms), "n": n}
    rows = (await s.execute(text(
        "SELECT c.id, ts_rank_cd(c.text_tsv, q.query) AS rank "
        "FROM document_chunks c JOIN documents d ON d.id = c.document_id, to_tsquery('simple', :q) AS q(query) "
        "WHERE c.org_id = :o AND d.org_id = :o AND d.deleted_at IS NULL AND c.text_tsv @@ q.query"
        + filters.sql(params) + " ORDER BY rank DESC, c.id LIMIT :n"), params)).all()
    return [(cid, float(rank)) for cid, rank in rows]


@dataclass
class Hit:
    chunk_id: UUID
    score: float
    dense: float | None = None
    keyword: float | None = None
    row: dict[str, Any] = field(default_factory=dict)


async def hybrid(s: AsyncSession, org_id: UUID, query: str, *, mode: str = "hybrid", k: int = 20,
                 filters: Filters | None = None) -> list[Hit]:
    filters = filters or Filters()
    dense: list[tuple[UUID, float]] = []
    keyword: list[tuple[UUID, float]] = []
    if mode in ("hybrid", "semantic"):
        try:
            dense = await dense_candidates(s, org_id, query, filters)
        except MLNotAvailable:
            if mode == "semantic":
                raise
            log.warning("dense_search_unavailable_falling_back_to_keyword")
    if mode in ("hybrid", "keyword"):
        keyword = await keyword_candidates(s, org_id, query, filters)
    hits: dict[UUID, Hit] = {}
    if mode == "semantic":
        for cid, sc in dense:
            hits[cid] = Hit(cid, sc, dense=sc)
    elif mode == "keyword":
        for cid, sc in keyword:
            hits[cid] = Hit(cid, sc, keyword=sc)
    else:
        for rank, (cid, sc) in enumerate(dense, start=1):
            h = hits.setdefault(cid, Hit(cid, 0.0))
            h.score += 1.0 / (RRF_K + rank)
            h.dense = sc
        for rank, (cid, sc) in enumerate(keyword, start=1):
            h = hits.setdefault(cid, Hit(cid, 0.0))
            h.score += 1.0 / (RRF_K + rank)
            h.keyword = sc
    ranked = sorted(hits.values(), key=lambda h: (-h.score, str(h.chunk_id)))[:k]
    if not ranked:
        return []
    rows = (await s.execute(text(
        "SELECT c.id AS chunk_id, c.document_id, c.page_number, c.text, c.bbox, d.filename, "
        "d.doc_type::text AS doc_type, d.risk_level::text AS risk_level "
        "FROM document_chunks c JOIN documents d ON d.id = c.document_id "
        "WHERE c.org_id = :o AND c.id = ANY(:ids)"), {"o": org_id, "ids": [h.chunk_id for h in ranked]})).mappings()
    by_id = {r["chunk_id"]: dict(r) for r in rows}
    out = []
    for h in ranked:
        if h.chunk_id in by_id:
            h.row = by_id[h.chunk_id]
            out.append(h)
    return out


def hit_out(h: Hit, terms: list[str]) -> dict[str, Any]:
    snippet, spans = make_snippet(h.row["text"], terms)
    return {"chunk_id": h.chunk_id,
            "document": {"id": h.row["document_id"], "filename": h.row["filename"], "doc_type": h.row["doc_type"],
                         "risk_level": h.row["risk_level"]},
            "page_number": h.row["page_number"], "snippet": snippet, "highlights": spans,
            "bbox": bbox_out(h.row["bbox"]), "score": round(h.score, 6),
            "scores": {"dense": round(h.dense, 6) if h.dense is not None else 0.0,
                       "keyword": round(h.keyword, 6) if h.keyword is not None else 0.0}}


async def search(s: AsyncSession, org_id: UUID, query: str, mode: str, k: int, filters: Filters) -> dict[str, Any]:
    t0 = time.perf_counter()
    hits = await hybrid(s, org_id, query, mode=mode, k=k, filters=filters)
    terms = query_terms(query)
    return {"query": query, "took_ms": int((time.perf_counter() - t0) * 1000),
            "results": [hit_out(h, terms) for h in hits]}


async def retrieve(s: AsyncSession, org_id: UUID, query: str, k: int,
                   document_ids: list[UUID] | None = None) -> list[Any]:
    """Retriever protocol: returns `intellidoc_ml.contracts.RetrievedChunk`s."""
    from intellidoc_ml.contracts import RetrievedChunk

    filters = Filters(document_ids=document_ids or None)
    hits = await hybrid(s, org_id, query, mode="hybrid", k=k, filters=filters)
    out = []
    for h in hits:
        bb = bbox_out(h.row["bbox"])
        out.append(RetrievedChunk(chunk_id=str(h.chunk_id), document_id=str(h.row["document_id"]),
                                  filename=h.row["filename"], page_number=h.row["page_number"], text=h.row["text"],
                                  bbox=tuple(bb) if bb else None, score=float(h.score)))
    return out


async def faiss_owner_map(s: AsyncSession, org_id: UUID, fids: list[int]) -> dict[int, UUID]:
    if not fids:
        return {}
    rows = (await s.execute(text("SELECT faiss_id, document_id FROM document_chunks WHERE org_id=:o "
                                 "AND faiss_id = ANY(:f)"), {"o": org_id, "f": fids})).all()
    return {int(fid): did for fid, did in rows}


async def similar_documents(s: AsyncSession, org_id: UUID, document_id: UUID, k: int,
                            doc_type: str | None = None, storage: Any = None) -> list[tuple[UUID, float]]:
    from app.core.storage import get_storage

    storage = storage or get_storage()
    vec = load_doc_vector(storage, org_id, document_id)
    if vec is None:
        return []
    allow = await allowed_faiss_ids(s, org_id, Filters(doc_types=[doc_type] if doc_type else None),
                                    exclude_document_id=document_id)
    if not allow:
        return []
    ml = get_ml()
    hits = await run_ml(ml.index_search, str(org_id), vec, min(len(allow), max(k * 10, 50)), allow)
    owners = await faiss_owner_map(s, org_id, [int(fid) for fid, _ in hits])
    best: dict[UUID, float] = {}
    for fid, sc in hits:
        did = owners.get(int(fid))
        if did is not None and did != document_id:
            best[did] = max(best.get(did, -1.0), float(sc))
    return sorted(best.items(), key=lambda x: -x[1])[:k]
