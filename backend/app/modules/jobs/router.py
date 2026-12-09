from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.enums import JobStatus
from app.core.db import get_session, get_sessionmaker
from app.core.pagination import Page, paginate
from app.core.security import CurrentUser, require_role
from app.core.sse import sse_event, sse_response
from app.modules.jobs import service
from app.modules.jobs.models import ProcessingJob
from app.modules.jobs.schemas import Job

router = APIRouter(prefix="/jobs", tags=["jobs"])
TERMINAL = {"succeeded", "failed", "cancelled"}


@router.get("", response_model=Page[Job])
async def list_jobs(status: JobStatus | None = None, limit: int = 25, cursor: str | None = None,
                    user: CurrentUser = Depends(require_role("admin")),
                    s: AsyncSession = Depends(get_session)) -> Page[Job]:
    repo = service.JobRepo(s, user.org_id)
    stmt = repo.select()
    if status:
        stmt = stmt.where(ProcessingJob.status == status.value)
    stmt = stmt.order_by(ProcessingJob.created_at.desc(), ProcessingJob.id)
    rows, nxt, total = await paginate(s, stmt, limit=limit, cursor=cursor, sort="jobs")
    return Page[Job](items=[await service.to_job_out(s, r[0]) for r in rows], next_cursor=nxt, total=total)


@router.get("/{job_id}", response_model=Job)
async def get_job(job_id: UUID, user: CurrentUser = Depends(require_role("viewer")),
                  s: AsyncSession = Depends(get_session)) -> Job:
    return await service.to_job_out(s, await service.get_job(s, user.org_id, job_id))


@router.post("/{job_id}/cancel", response_model=Job)
async def cancel_job(job_id: UUID, user: CurrentUser = Depends(require_role("analyst")),
                     s: AsyncSession = Depends(get_session)) -> Job:
    return await service.to_job_out(s, await service.cancel(s, user.org_id, job_id))


async def job_event_stream(request: Request | None, org_id: UUID, job_id: UUID, poll: float = 0.5,
                           max_seconds: float = 3600) -> AsyncIterator[str]:
    seen_stage: dict[str, tuple[object, ...]] = {}
    last_status: tuple[str, str] | None = None
    started = time.monotonic()
    last_ping = started
    sm = get_sessionmaker()
    while True:
        async with sm() as s:
            job_row = (await s.execute(text(
                "SELECT j.status::text AS status, d.status::text AS document_status FROM processing_jobs j "
                "JOIN documents d ON d.id = j.document_id WHERE j.id = :id AND j.org_id = :o"),
                {"id": job_id, "o": org_id})).mappings().first()
            if job_row is None:
                yield sse_event("error", {"code": "JOB_NOT_FOUND", "message": "Job not found"})
                return
            job = await service.get_job(s, org_id, job_id)
            out = await service.to_job_out(s, job)
        for st in out.stages:
            key = (st.status, st.progress_pct, st.message, st.finished_at)
            if seen_stage.get(st.stage) != key:
                seen_stage[st.stage] = key
                yield sse_event("stage", st)
        status = (job_row["status"], job_row["document_status"])
        if status != last_status:
            last_status = status
            yield sse_event("status", {"job_id": job_id, "status": status[0], "document_status": status[1]})
        if status[0] in TERMINAL:
            yield sse_event("done", {"job_id": job_id, "document_status": status[1]})
            return
        now = time.monotonic()
        if now - started > max_seconds:
            return
        if now - last_ping > 15:
            last_ping = now
            yield ": ping\n\n"
        if request is not None and await request.is_disconnected():
            return
        await asyncio.sleep(poll)


@router.get("/{job_id}/events")
async def job_events(job_id: UUID, request: Request, user: CurrentUser = Depends(require_role("viewer")),
                     s: AsyncSession = Depends(get_session)) -> StreamingResponse:
    await service.get_job(s, user.org_id, job_id)  # 404 before opening the stream
    return sse_response(job_event_stream(request, user.org_id, job_id))
