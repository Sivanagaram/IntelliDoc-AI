from __future__ import annotations

import io
from datetime import datetime
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile

from app.contracts.dto import DocumentSummary
from app.core import idempotency
from app.core.config import get_settings
from app.core.db import get_session
from app.core.errors import NotFound, ValidationFailed
from app.core.pagination import Page, paginate
from app.core.schemas import f
from app.core.security import CurrentUser, client_ip, rate_limit, require_role
from app.core.storage import get_storage
from app.modules.documents import service
from app.modules.documents.schemas import (
    DocumentDetail,
    DocumentPatch,
    PageInfo,
    ReprocessIn,
    UploadResponse,
)
from app.modules.jobs import service as jobs_service
from app.modules.jobs.schemas import Job

router = APIRouter(prefix="/documents", tags=["documents"])


async def build_detail(s: AsyncSession, org_id: UUID, document_id: UUID) -> DocumentDetail:
    from app.modules.genai import service as genai_service

    doc = await service.get_document(s, org_id, document_id)
    summary = await service.get_summary(s, org_id, document_id)
    return DocumentDetail(**summary.model_dump(), size_bytes=doc.size_bytes, sha256=doc.sha256.strip(),
                          language=doc.language, error_message=doc.error_message,
                          latest_job=await jobs_service.latest_job_out(s, org_id, document_id),
                          summary=await genai_service.get_summary_out(s, org_id, document_id, "executive"))


@router.post("", response_model=UploadResponse, status_code=202, dependencies=[Depends(rate_limit("upload"))])
async def upload_documents(request: Request, user: CurrentUser = Depends(require_role("analyst")),
                           s: AsyncSession = Depends(get_session),
                           idempotency_key: str | None = Header(None, alias="Idempotency-Key")) -> UploadResponse:
    cached = idempotency.get("upload", str(user.id), idempotency_key)
    if cached is not None:
        return cached
    settings = get_settings()
    max_bytes = settings.max_upload_mb * 1024 * 1024
    ctype = request.headers.get("content-type", "")
    if not ctype.startswith("multipart/form-data"):
        raise ValidationFailed("Expected multipart/form-data with files[]", code="VALIDATION_ERROR")
    form = await request.form(max_files=settings.max_upload_files + 5, max_fields=50,
                              max_part_size=max_bytes + 1024)
    uploads = [v for v in form.getlist("files[]") + form.getlist("files") if isinstance(v, UploadFile)]
    if not uploads:
        raise ValidationFailed("At least one file is required in files[]", details={"field": "files[]"})
    if len(uploads) > settings.max_upload_files:
        raise ValidationFailed(f"At most {settings.max_upload_files} files per request",
                               details={"field": "files[]", "count": len(uploads)})
    tags_raw = form.get("tags")
    tags = service.normalize_tags(tags_raw if isinstance(tags_raw, str) else None)
    files: list[tuple[str, bytes | None, str | None]] = []
    for up in uploads:
        data = await up.read(max_bytes + 1)
        if len(data) > max_bytes:
            files.append((up.filename or "upload", None, "PAYLOAD_TOO_LARGE"))
        else:
            files.append((up.filename or "upload", data, None))
        await up.close()
    results = await service.upload(s, user, files, tags, client_ip(request))
    resp = UploadResponse(items=results)
    idempotency.put("upload", str(user.id), idempotency_key, resp)
    return resp


@router.get("", response_model=Page[DocumentSummary])
async def list_documents(
    status: str | None = None, doc_type: str | None = None, risk_level: str | None = None,
    tag: str | None = None, q: str | None = None,
    from_: datetime | None = Query(None, alias="from"), to: datetime | None = None,
    sort: str = "created_at:desc", limit: int = 25, cursor: str | None = None,
    user: CurrentUser = Depends(require_role("viewer")), s: AsyncSession = Depends(get_session),
) -> Page[DocumentSummary]:
    stmt = service.apply_list_filters(service.summary_select(user.org_id), status=status, doc_type=doc_type,
                                      risk_level=risk_level, tag=tag, q=q, from_=from_, to=to, sort=sort)
    rows, nxt, total = await paginate(s, stmt, limit=limit, cursor=cursor, sort=f"docs:{sort}")
    return Page[DocumentSummary](items=[service.summary_from_row(r) for r in rows], next_cursor=nxt, total=total)


@router.get("/{document_id}", response_model=DocumentDetail)
async def get_document(document_id: UUID, user: CurrentUser = Depends(require_role("viewer")),
                       s: AsyncSession = Depends(get_session)) -> DocumentDetail:
    return await build_detail(s, user.org_id, document_id)


@router.patch("/{document_id}", response_model=DocumentDetail)
async def patch_document(document_id: UUID, body: DocumentPatch, user: CurrentUser = Depends(require_role("analyst")),
                         s: AsyncSession = Depends(get_session)) -> DocumentDetail:
    await service.patch(s, user, document_id, body.tags, body.filename)
    return await build_detail(s, user.org_id, document_id)


@router.delete("/{document_id}", status_code=204)
async def delete_document(document_id: UUID, user: CurrentUser = Depends(require_role("analyst")),
                          s: AsyncSession = Depends(get_session)) -> Response:
    await service.soft_delete(s, user, document_id)
    return Response(status_code=204)


@router.get("/{document_id}/file")
async def get_file(document_id: UUID, download: bool = False, user: CurrentUser = Depends(require_role("viewer")),
                   s: AsyncSession = Depends(get_session)) -> StreamingResponse:
    doc = await service.get_document(s, user.org_id, document_id)
    storage = get_storage()
    if not storage.exists(doc.storage_key):
        raise NotFound("Original file missing from storage", code="DOCUMENT_FILE_MISSING")
    disp = "attachment" if download else "inline"
    return StreamingResponse(storage.iter_chunks(doc.storage_key), media_type=doc.mime_type, headers={
        "Content-Disposition": f"{disp}; filename*=UTF-8''{quote(doc.filename)}",
        "Content-Length": str(doc.size_bytes), "Cache-Control": "private, max-age=300"})


@router.get("/{document_id}/pages", response_model=list[PageInfo])
async def list_pages(document_id: UUID, user: CurrentUser = Depends(require_role("viewer")),
                     s: AsyncSession = Depends(get_session)) -> list[PageInfo]:
    await service.get_document(s, user.org_id, document_id)
    return [PageInfo(page_number=p.page_number, width_px=p.width_px, height_px=p.height_px,
                     has_text_layer=p.has_text_layer, ocr_confidence=f(p.ocr_confidence))
            for p in await service.get_pages(s, user.org_id, document_id)]


@router.get("/{document_id}/pages/{page_number}/image")
async def page_image(document_id: UUID, page_number: int, width: int | None = Query(None, ge=16, le=4000),
                     user: CurrentUser = Depends(require_role("viewer")),
                     s: AsyncSession = Depends(get_session)) -> Response:
    await service.get_document(s, user.org_id, document_id)
    page = await service.get_page(s, user.org_id, document_id, page_number)
    storage = get_storage()
    if not storage.exists(page.image_key):
        raise NotFound("Page image missing", code="PAGE_IMAGE_MISSING")
    data = storage.get(page.image_key)
    if width and width < page.width_px:
        from PIL import Image

        img: Image.Image = Image.open(io.BytesIO(data))
        h = max(1, round(img.height * width / img.width))
        img = img.resize((width, h), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        data = buf.getvalue()
    return Response(content=data, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


@router.post("/{document_id}/reprocess", response_model=Job, status_code=202)
async def reprocess(document_id: UUID, body: ReprocessIn | None = None,
                    user: CurrentUser = Depends(require_role("analyst")), s: AsyncSession = Depends(get_session),
                    idempotency_key: str | None = Header(None, alias="Idempotency-Key")) -> Job:
    cached = idempotency.get("reprocess", str(user.id), idempotency_key)
    if cached is not None:
        return cached
    stages = [st.value for st in body.stages] if body and body.stages else None
    job_id = await service.reprocess(s, user, document_id, stages)
    out = await jobs_service.to_job_out(s, await jobs_service.get_job(s, user.org_id, job_id))
    idempotency.put("reprocess", str(user.id), idempotency_key, out)
    return out
