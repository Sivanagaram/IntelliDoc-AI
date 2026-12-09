"""Retention hard-delete: purge soft-deleted documents older than organizations.settings.retention_days.

For each expired document, in its own transaction (row locked with SKIP LOCKED, so concurrent workers and
`scripts/purge.py` never double-process):
  1. remove the document's FAISS ids from its org's index (`ml.index_remove(org_id, ids)`);
  2. delete its storage objects: the per-document directory (original, page PNGs, native-text sidecars) and the
     document vector;
  3. DELETE the documents row (pages, jobs, chunks, extraction, risk, summaries cascade);
  4. audit-log `document.purged` with counts.
Idempotent: purged rows no longer match; storage/FAISS removal of missing items is a no-op.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import text

from app.core import metrics
from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.ml import MLNotAvailable, get_ml, run_ml
from app.core.storage import get_storage
from app.modules.audit import service as audit

log = structlog.get_logger("retention")

CANDIDATES_SQL = """
    SELECT d.id, d.org_id, d.filename, d.storage_key, d.deleted_at,
           coalesce((o.settings ->> 'retention_days')::int, :default_days) AS retention_days
      FROM documents d JOIN organizations o ON o.id = d.org_id
     WHERE d.deleted_at IS NOT NULL
       AND d.deleted_at < coalesce(CAST(:now AS timestamptz), now())
             - make_interval(days => coalesce((o.settings ->> 'retention_days')::int, :default_days))
     ORDER BY d.deleted_at
     LIMIT :lim
"""


async def find_expired(now: datetime | None = None, limit: int | None = None) -> list[dict[str, Any]]:
    s_ = get_settings()
    async with get_sessionmaker()() as s:
        rows = (await s.execute(text(CANDIDATES_SQL), {
            "now": now, "default_days": s_.default_retention_days,
            "lim": limit or s_.retention_purge_batch})).mappings().all()
    return [dict(r) for r in rows]


async def purge_document(document_id: UUID, *, ml: Any | None, now: datetime | None = None) -> dict[str, Any] | None:
    """Purge one expired document. Returns counts, or None if it is no longer eligible / locked elsewhere."""
    s_ = get_settings()
    storage = get_storage()
    async with get_sessionmaker()() as s:
        row = (await s.execute(text(
            "SELECT d.id, d.org_id, d.filename, d.storage_key, d.deleted_at FROM documents d "
            "JOIN organizations o ON o.id = d.org_id "
            "WHERE d.id = :id AND d.deleted_at IS NOT NULL AND d.deleted_at < coalesce(CAST(:now AS timestamptz), "
            "now()) - make_interval(days => coalesce((o.settings ->> 'retention_days')::int, :default_days)) "
            "FOR UPDATE OF d SKIP LOCKED"),
            {"id": document_id, "now": now, "default_days": s_.default_retention_days})).mappings().first()
        if row is None:
            return None
        org_id: UUID = row["org_id"]
        faiss_ids = [int(x) for x in (await s.execute(text(
            "SELECT faiss_id FROM document_chunks WHERE org_id = :o AND document_id = :d"),
            {"o": org_id, "d": document_id})).scalars()]
        pages = int((await s.execute(text("SELECT count(*) FROM document_pages WHERE document_id = :d"),
                                     {"d": document_id})).scalar_one())
        if faiss_ids:
            if ml is None:
                log.warning("purge_skipped_ml_unavailable", document_id=str(document_id), faiss_ids=len(faiss_ids))
                await s.rollback()
                return None
            await run_ml(ml.index_remove, str(org_id), faiss_ids)
        base = str(row["storage_key"]).rsplit("/", 1)[0]
        files = 0
        if base and base != str(row["storage_key"]) and base.startswith(f"{org_id}/"):
            files += storage.delete_prefix(base)
        else:  # unexpected key layout: only remove the original object
            if storage.exists(row["storage_key"]):
                storage.delete(row["storage_key"])
                files += 1
        vec_key = f"{org_id}/vectors/{document_id}.npy"
        if storage.exists(vec_key):
            storage.delete(vec_key)
            files += 1
        await s.execute(text("DELETE FROM documents WHERE id = :d AND org_id = :o"), {"d": document_id, "o": org_id})
        counts = {"filename": row["filename"], "deleted_at": row["deleted_at"].isoformat(), "pages": pages,
                  "chunks": len(faiss_ids), "faiss_ids_removed": len(faiss_ids), "files_removed": files}
        await audit.log(s, org_id, "document.purged", target_type="document", target_id=document_id,
                        metadata=counts)
        await s.commit()
    metrics.DOCUMENTS_PURGED.inc()
    log.info("document_purged", document_id=str(document_id), org_id=str(org_id), **{
        k: v for k, v in counts.items() if k != "filename"})
    return {"document_id": str(document_id), "org_id": str(org_id), **counts}


async def purge_expired(now: datetime | None = None, *, dry_run: bool = False,
                        ml: Any | None = None) -> dict[str, Any]:
    """Purge all expired documents (in batches). Safe to run concurrently and repeatedly."""
    if ml is None:
        try:
            ml = get_ml()
        except MLNotAvailable:
            ml = None
    candidates = await find_expired(now)
    if dry_run:
        return {"dry_run": True, "candidates": [{"document_id": str(c["id"]), "org_id": str(c["org_id"]),
                                                 "filename": c["filename"], "retention_days": c["retention_days"]}
                                                for c in candidates]}
    purged: list[dict[str, Any]] = []
    skipped = 0
    for c in candidates:
        try:
            res = await purge_document(c["id"], ml=ml, now=now)
        except Exception:  # noqa: BLE001  (one bad document must not stop the sweep)
            log.exception("purge_document_failed", document_id=str(c["id"]))
            res = None
        if res is None:
            skipped += 1
        else:
            purged.append(res)
    if purged or skipped:
        log.info("retention_purge", purged=len(purged), skipped=skipped)
    return {"purged": len(purged), "skipped": skipped, "documents": purged}
