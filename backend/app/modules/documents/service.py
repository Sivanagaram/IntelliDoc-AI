"""Documents: upload/dedup, listing, detail, pages; DocumentReader for other modules and pipeline stages."""
from __future__ import annotations

import hashlib
import io
import secrets
import zipfile
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Select, and_, func, literal_column, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnClause

from app.contracts.dto import DocumentSummary, UserRef
from app.core.config import get_settings
from app.core.errors import NotFound, ValidationFailed
from app.core.events import Event, publish
from app.core.repository import TenantScopedRepository
from app.core.schemas import f
from app.core.security import CurrentUser, utcnow
from app.core.storage import get_storage
from app.modules.audit import service as audit
from app.modules.documents.models import Document, DocumentPage
from app.modules.documents.schemas import UploadResult
from app.modules.jobs import service as jobs_service
from app.modules.users.models import User


class DocumentRepo(TenantScopedRepository[Document]):
    model = Document


class PageRepo(TenantScopedRepository[DocumentPage]):
    model = DocumentPage


# --------------------------------------------------------------------------- file sniffing
MIME_PDF, MIME_PNG, MIME_JPEG, MIME_TIFF = "application/pdf", "image/png", "image/jpeg", "image/tiff"
MIME_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def sniff_mime(data: bytes) -> str | None:
    """Detect the real type from magic bytes (client-provided content types are ignored)."""
    if data.startswith(b"%PDF-"):
        return MIME_PDF
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return MIME_PNG
    if data.startswith(b"\xff\xd8\xff"):
        return MIME_JPEG
    if data.startswith(b"II*\x00") or data.startswith(b"MM\x00*"):
        return MIME_TIFF
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if "word/document.xml" in z.namelist():
                    return MIME_DOCX
        except zipfile.BadZipFile:
            return None
    return None


# --------------------------------------------------------------------------- summaries
CLASS_CONF: ColumnClause[Any] = literal_column(
    "(SELECT c.confidence FROM document_classifications c WHERE c.document_id = documents.id AND c.is_current)")
OPEN_FINDINGS: ColumnClause[Any] = literal_column(
    "(SELECT count(*) FROM risk_findings rf JOIN risk_assessments ra ON ra.id = rf.assessment_id AND ra.is_current "
    "WHERE rf.document_id = documents.id AND rf.status = 'open')")


def summary_select(org_id: UUID) -> Select[Any]:
    return (select(Document, User.full_name, CLASS_CONF.label("class_conf"), OPEN_FINDINGS.label("open_findings"))
            .outerjoin(User, User.id == Document.uploaded_by)
            .where(Document.org_id == org_id, Document.deleted_at.is_(None)))


def summary_from_row(row: Any) -> DocumentSummary:
    d, uploader_name, cc, of = row
    return DocumentSummary(
        id=d.id, filename=d.filename, mime_type=d.mime_type, page_count=d.page_count, status=d.status,
        doc_type=d.doc_type, classification_confidence=f(cc), risk_score=f(d.risk_score), risk_level=d.risk_level,
        open_findings=int(of or 0), tags=list(d.tags or []),
        uploaded_by=UserRef(id=d.uploaded_by, full_name=uploader_name) if d.uploaded_by and uploader_name else None,
        created_at=d.created_at, processed_at=d.processed_at)


async def summaries_by_ids(s: AsyncSession, org_id: UUID, ids: list[UUID]) -> dict[UUID, DocumentSummary]:
    if not ids:
        return {}
    rows = (await s.execute(summary_select(org_id).where(Document.id.in_(ids)))).all()
    return {r[0].id: summary_from_row(r) for r in rows}


SORTABLE = {"created_at": Document.created_at, "filename": Document.filename, "risk_score": Document.risk_score,
            "processed_at": Document.processed_at, "size_bytes": Document.size_bytes, "status": Document.status,
            "page_count": Document.page_count, "updated_at": Document.updated_at}


def apply_list_filters(stmt: Select[Any], *, status: str | None, doc_type: str | None, risk_level: str | None,
                       tag: str | None, q: str | None, from_: datetime | None, to: datetime | None,
                       sort: str) -> Select[Any]:
    if status:
        stmt = stmt.where(Document.status.in_(status.split(",")))
    if doc_type:
        stmt = stmt.where(Document.doc_type.in_(doc_type.split(",")))
    if risk_level:
        stmt = stmt.where(Document.risk_level.in_(risk_level.split(",")))
    if tag:
        stmt = stmt.where(Document.tags.contains([tag]))
    if q:
        stmt = stmt.where(or_(Document.full_text_tsv.op("@@")(func.websearch_to_tsquery("simple", q)),
                              Document.filename.ilike(f"%{q}%")))
    if from_:
        stmt = stmt.where(Document.created_at >= from_)
    if to:
        stmt = stmt.where(Document.created_at <= to)
    field, _, direction = (sort or "created_at:desc").partition(":")
    col = SORTABLE.get(field)
    if col is None or direction not in ("", "asc", "desc"):
        raise ValidationFailed("Invalid sort", details={"sort": sort, "allowed": sorted(SORTABLE)})
    order = col.asc().nulls_last() if direction == "asc" else col.desc().nulls_last()
    return stmt.order_by(order, Document.id.desc())


# --------------------------------------------------------------------------- reads
async def get_document(s: AsyncSession, org_id: UUID, document_id: UUID, *, include_deleted: bool = False) -> Document:
    stmt = DocumentRepo(s, org_id).select().where(Document.id == document_id)
    if not include_deleted:
        stmt = stmt.where(Document.deleted_at.is_(None))
    doc = (await s.execute(stmt)).scalar_one_or_none()
    if doc is None:
        raise NotFound("Document not found", code="DOCUMENT_NOT_FOUND")
    return doc


async def get_summary(s: AsyncSession, org_id: UUID, document_id: UUID) -> DocumentSummary:
    row = (await s.execute(summary_select(org_id).where(Document.id == document_id))).first()
    if row is None:
        raise NotFound("Document not found", code="DOCUMENT_NOT_FOUND")
    return summary_from_row(row)


async def get_pages(s: AsyncSession, org_id: UUID, document_id: UUID) -> list[DocumentPage]:
    repo = PageRepo(s, org_id)
    return list((await s.execute(repo.select().where(DocumentPage.document_id == document_id)
                                 .order_by(DocumentPage.page_number))).scalars())


async def get_page(s: AsyncSession, org_id: UUID, document_id: UUID, page_number: int) -> DocumentPage:
    repo = PageRepo(s, org_id)
    page = (await s.execute(repo.select().where(DocumentPage.document_id == document_id,
                                                DocumentPage.page_number == page_number))).scalar_one_or_none()
    if page is None:
        raise NotFound("Page not found", code="PAGE_NOT_FOUND")
    return page


def build_document_text(pages: list[DocumentPage]) -> Any:
    """Rebuild an `intellidoc_ml.contracts.DocumentText` from stored OCR results."""
    from intellidoc_ml.contracts import DocumentText, OCRBlock, OCRLine, PageOCR

    out = []
    for p in pages:
        blocks = []
        for b in (p.ocr_json or {}).get("blocks", []):
            lines = tuple(OCRLine(text=ln.get("text", ""), bbox=tuple(ln.get("bbox") or (0, 0, 0, 0)),
                                  confidence=float(ln.get("confidence", ln.get("conf", 0.0)) or 0.0))
                          for ln in b.get("lines", []))
            blocks.append(OCRBlock(type=b.get("type", "text"), bbox=tuple(b.get("bbox") or (0, 0, 1, 1)),
                                   lines=lines))
        out.append(PageOCR(page_number=p.page_number, text=p.text or "", blocks=tuple(blocks),
                           confidence=float(p.ocr_confidence or 0.0), engine=p.ocr_engine or "unknown"))
    return DocumentText(pages=tuple(out))


async def load_document_text(s: AsyncSession, org_id: UUID, document_id: UUID) -> Any:
    return build_document_text(await get_pages(s, org_id, document_id))


async def set_denormalised(s: AsyncSession, org_id: UUID, document_id: UUID, **values: Any) -> None:
    allowed = {"doc_type", "risk_score", "risk_level", "status", "page_count", "language", "error_message",
               "processed_at"}
    vals = {k: v for k, v in values.items() if k in allowed}
    if vals:
        doc = await get_document(s, org_id, document_id, include_deleted=True)
        for k, v in vals.items():
            setattr(doc, k, v)
        doc.updated_at = utcnow()


async def refresh_full_text_tsv(s: AsyncSession, org_id: UUID, document_id: UUID) -> None:
    await s.execute(text("""
        UPDATE documents d SET full_text_tsv = (
            SELECT to_tsvector('simple', coalesce(string_agg(p.text, ' ' ORDER BY p.page_number), ''))
              FROM document_pages p WHERE p.document_id = d.id)
         WHERE d.id = :d AND d.org_id = :o"""), {"d": document_id, "o": org_id})


# --------------------------------------------------------------------------- writes
async def upload(s: AsyncSession, user: CurrentUser, files: list[tuple[str, bytes | None, str | None]],
                 tags: list[str], ip: str | None) -> list[UploadResult]:
    """`files` = [(filename, data or None if rejected early, early_error_code)]."""
    storage = get_storage()
    repo = DocumentRepo(s, user.org_id)
    results: list[UploadResult] = []
    seen: dict[str, UUID] = {}
    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    for filename, data, early_error in files:
        filename = (filename or "upload").replace("\\", "/").split("/")[-1][:255] or "upload"
        if early_error or data is None:
            results.append(UploadResult(document_id=None, filename=filename, status="rejected",
                                        error=early_error or "UNREADABLE"))
            continue
        if len(data) == 0:
            results.append(UploadResult(document_id=None, filename=filename, status="rejected", error="EMPTY_FILE"))
            continue
        if len(data) > max_bytes:
            results.append(UploadResult(document_id=None, filename=filename, status="rejected",
                                        error="PAYLOAD_TOO_LARGE"))
            continue
        mime = sniff_mime(data)
        if mime is None:
            results.append(UploadResult(document_id=None, filename=filename, status="rejected",
                                        error="UNSUPPORTED_MEDIA_TYPE"))
            continue
        digest = hashlib.sha256(data).hexdigest()
        if digest in seen:
            results.append(UploadResult(document_id=seen[digest], filename=filename, status="duplicate",
                                        duplicate_of=seen[digest]))
            continue
        existing = (await s.execute(repo.select().where(Document.sha256 == digest))).scalar_one_or_none()
        if existing is not None and existing.deleted_at is None:
            seen[digest] = existing.id
            results.append(UploadResult(document_id=existing.id, filename=filename, status="duplicate",
                                        duplicate_of=existing.id))
            continue
        if existing is not None:
            # previously soft-deleted: restore and reprocess instead of violating UNIQUE(org_id, sha256)
            doc = existing
            doc.deleted_at = None
            doc.filename = filename
            doc.status = "queued"
            doc.uploaded_by = user.id
            doc.tags = tags
            doc.updated_at = utcnow()
        else:
            key = f"{user.org_id}/{secrets.token_hex(16)}"
            storage.put(f"{key}/original", data)
            doc = Document(org_id=user.org_id, uploaded_by=user.id, filename=filename, mime_type=mime,
                           size_bytes=len(data), sha256=digest, storage_key=f"{key}/original", status="queued",
                           tags=tags)
            repo.add(doc)
        await s.flush()
        job_id = await jobs_service.enqueue(s, user.org_id, doc.id, None, requested_by=user.id)
        await audit.log(s, user.org_id, "document.upload", actor_id=user.id, target_type="document",
                        target_id=doc.id, ip=ip, metadata={"filename": filename, "size_bytes": len(data),
                                                           "mime_type": mime, "sha256": digest})
        seen[digest] = doc.id
        results.append(UploadResult(document_id=doc.id, filename=filename, status="queued", job_id=job_id))
    await s.commit()
    for r in results:
        if r.status == "queued":
            await publish(Event("document.uploaded", str(user.org_id),
                                {"document_id": str(r.document_id), "job_id": str(r.job_id)}))
    return results


def normalize_tags(raw: str | list[str] | None) -> list[str]:
    if raw is None:
        return []
    items = raw if isinstance(raw, list) else raw.split(",")
    out: list[str] = []
    for t in items:
        t = t.strip()[:64]
        if t and t not in out:
            out.append(t)
    return out[:50]


async def patch(s: AsyncSession, user: CurrentUser, document_id: UUID, tags: list[str] | None,
                filename: str | None) -> None:
    doc = await get_document(s, user.org_id, document_id)
    changes: dict[str, Any] = {}
    if tags is not None:
        doc.tags = normalize_tags(tags)
        changes["tags"] = doc.tags
    if filename is not None:
        doc.filename = filename.replace("\\", "/").split("/")[-1]
        changes["filename"] = doc.filename
    doc.updated_at = utcnow()
    await audit.log(s, user.org_id, "document.update", actor_id=user.id, target_type="document",
                    target_id=doc.id, metadata=changes)
    await s.commit()


async def soft_delete(s: AsyncSession, user: CurrentUser, document_id: UUID) -> None:
    doc = await get_document(s, user.org_id, document_id)
    doc.deleted_at = utcnow()
    doc.updated_at = utcnow()
    await s.execute(text("UPDATE processing_jobs SET status='cancelled', finished_at=now() "
                         "WHERE document_id=:d AND org_id=:o AND status='queued'"), {"d": doc.id, "o": user.org_id})
    await audit.log(s, user.org_id, "document.delete", actor_id=user.id, target_type="document", target_id=doc.id)
    await s.commit()


async def reprocess(s: AsyncSession, user: CurrentUser, document_id: UUID, stages: list[str] | None,
                    priority: int = 5) -> UUID:
    doc = await get_document(s, user.org_id, document_id)
    job_id = await jobs_service.enqueue(s, user.org_id, doc.id, stages, requested_by=user.id, priority=priority)
    doc.status = "queued"
    doc.updated_at = utcnow()
    await audit.log(s, user.org_id, "document.reprocess", actor_id=user.id, target_type="document",
                    target_id=doc.id, metadata={"stages": jobs_service.normalize_stages(stages)})
    await s.commit()
    return job_id


def and_not_deleted() -> Any:
    return and_(Document.deleted_at.is_(None))
