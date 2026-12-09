"""Runs claimed jobs stage by stage: records job_stage_runs, retries, status transitions."""
from __future__ import annotations

import asyncio
import os
import socket
import time
import traceback
from collections.abc import Sequence
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import text

from app.contracts.enums import STAGE_ORDER
from app.contracts.pipeline import StageContext, StageError, StageResult
from app.core import metrics as prom
from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.events import Event, publish
from app.core.ml import get_ml
from app.core.storage import get_storage
from app.pipeline.queue import ClaimedJob, queue
from app.pipeline.registry import NON_FATAL_STAGES, load_stage

log = structlog.get_logger("pipeline")

STATUS_DECIDING_STAGES = {"classify", "extract", "risk"}


def default_worker_id() -> str:
    return get_settings().worker_id or f"{socket.gethostname()}:{os.getpid()}"


async def _stage_row(job_id: UUID, stage: str, **vals: Any) -> None:
    """Upsert the (job, stage) run row in its own short transaction so SSE readers see it immediately."""
    import json

    cols = {"status": None, "progress_pct": None, "message": None, "model_versions": None, "metrics": None,
            "error": None, "started_at": None, "finished_at": None}
    cols.update(vals)
    sets = []
    params: dict[str, Any] = {"job": job_id, "stage": stage}
    for k, v in vals.items():
        if k in ("model_versions", "metrics"):
            params[k] = json.dumps(v or {})
            sets.append(f"{k} = CAST(:{k} AS jsonb)")
        elif k in ("started_at", "finished_at") and v == "now":
            sets.append(f"{k} = now()")
        elif k == "status":
            params[k] = v
            sets.append("status = CAST(:status AS job_status)")
        else:
            params[k] = v
            sets.append(f"{k} = :{k}")
    async with get_sessionmaker()() as s:
        await s.execute(text(
            "INSERT INTO job_stage_runs (job_id, stage, status) VALUES (:job, CAST(:stage AS stage_key), 'queued') "
            "ON CONFLICT (job_id, stage) DO NOTHING"), {"job": job_id, "stage": stage})
        if sets:
            await s.execute(text(f"UPDATE job_stage_runs SET {', '.join(sets)} "
                                 "WHERE job_id = :job AND stage = CAST(:stage AS stage_key)"), params)
        await s.commit()


async def _doc_status(document_id: UUID, status: str, error: str | None = None, processed: bool = False) -> None:
    async with get_sessionmaker()() as s:
        await s.execute(text(
            "UPDATE documents SET status = CAST(:st AS document_status), error_message = :err, updated_at = now()"
            + (", processed_at = now()" if processed else "") + " WHERE id = :d"),
            {"st": status, "err": error, "d": document_id})
        await s.commit()


async def _final_status(org_id: UUID, document_id: UUID, stages: Sequence[str], previous: str) -> str:
    from app.modules.extraction import service as extraction_service
    from app.modules.users import service as users_service

    if not STATUS_DECIDING_STAGES.intersection(stages) and previous in ("completed", "needs_review"):
        return previous
    async with get_sessionmaker()() as s:
        settings = await users_service.get_org_settings(s, org_id)
        reasons = await extraction_service.review_reasons(s, org_id, document_id,
                                                          float(settings.get("review_threshold", 0.7)))
    return "needs_review" if reasons else "completed"


async def run_job(job: ClaimedJob, worker_id: str) -> str:
    """Run one claimed job. Returns the final job status."""
    from app.modules.users import service as users_service

    structlog.contextvars.bind_contextvars(job_id=str(job.id), document_id=str(job.document_id),
                                           org_id=str(job.org_id))
    sm = get_sessionmaker()
    try:
        ml = get_ml()
    except Exception as exc:  # noqa: BLE001
        async with sm() as s:
            retry = await queue.fail(s, job.id, f"ML service unavailable: {exc}")
            await s.commit()
        await _doc_status(job.document_id, "queued" if retry else "failed", None if retry else str(exc))
        return "queued" if retry else "failed"

    async with sm() as s:
        row = (await s.execute(text("SELECT status::text, deleted_at FROM documents WHERE id = :d"),
                               {"d": job.document_id})).first()
        previous = row[0] if row else "uploaded"
        org_settings = await users_service.get_org_settings(s, job.org_id)
        await s.execute(text("UPDATE documents SET status='processing', error_message=NULL, updated_at=now() "
                             "WHERE id=:d"), {"d": job.document_id})
        await s.commit()

    stages = [st.value for st in STAGE_ORDER if st.value in job.stages]
    for st in stages:
        await _stage_row(job.id, st, status="queued", progress_pct=0, message=None, error=None,
                         started_at=None, finished_at=None)
    scratch: dict[str, Any] = {}
    storage = get_storage()
    log.info("job_started", stages=stages, attempt=job.attempts)

    for key in stages:
        async with sm() as hs:
            current = await queue.heartbeat(hs, job.id, worker_id)
        if current != "running":
            log.info("job_stopped", reason=current)
            await _stage_row(job.id, key, status="cancelled", message="job cancelled")
            await _doc_status(job.document_id, previous if previous in ("completed", "needs_review") else "uploaded")
            return current or "cancelled"
        structlog.contextvars.bind_contextvars(stage=key)
        await _stage_row(job.id, key, status="running", progress_pct=0, started_at="now", finished_at=None,
                         error=None, message="started")
        t0 = time.perf_counter()

        async def progress(pct: int, message: str, _key: str = key) -> None:
            await _stage_row(job.id, _key, progress_pct=max(0, min(100, int(pct))), message=message[:500])

        try:
            stage = load_stage(key)
            async with sm() as s:
                ctx = StageContext(job_id=job.id, org_id=job.org_id, document_id=job.document_id, session=s,
                                   storage=storage, ml=ml, org_settings=org_settings, progress=progress,
                                   scratch=scratch)
                result: StageResult = await stage.run(ctx)
                await s.commit()
            duration = int((time.perf_counter() - t0) * 1000)
            metrics = {"duration_ms": duration, **(result.metrics or {})}
            await _stage_row(job.id, key, status="succeeded", progress_pct=100, finished_at="now", metrics=metrics,
                             model_versions=result.model_versions or {}, message=result.message or "done")
            log.info("stage_succeeded", duration_ms=duration)
            prom.STAGE_DURATION.labels(key, "succeeded").observe(duration / 1000)
            await publish(Event("document.stage_completed", str(job.org_id),
                                {"document_id": str(job.document_id), "job_id": str(job.id), "stage": key}))
        except Exception as exc:  # noqa: BLE001
            duration = int((time.perf_counter() - t0) * 1000)
            prom.STAGE_DURATION.labels(key, "failed").observe(duration / 1000)
            err = f"{type(exc).__name__}: {exc}"
            log.error("stage_failed", error=err, tb=traceback.format_exc(limit=8))
            await _stage_row(job.id, key, status="failed", finished_at="now", error=err[:4000],
                             metrics={"duration_ms": duration}, message="failed")
            if key in NON_FATAL_STAGES:
                continue
            async with sm() as s:
                if isinstance(exc, StageError):
                    await s.execute(text("UPDATE processing_jobs SET attempts = max_attempts WHERE id = :id"),
                                    {"id": job.id})
                retry = await queue.fail(s, job.id, f"[{key}] {err}")
                await s.commit()
            if retry:
                await _doc_status(job.document_id, "queued", f"[{key}] {err} (will retry)")
                return "queued"
            await _doc_status(job.document_id, "failed", f"[{key}] {err}")
            await publish(Event("document.completed", str(job.org_id),
                                {"document_id": str(job.document_id), "status": "failed"}))
            return "failed"
        finally:
            structlog.contextvars.unbind_contextvars("stage")

    final = await _final_status(job.org_id, job.document_id, stages, previous)
    async with sm() as s:
        await s.execute(text("UPDATE documents SET status = CAST(:st AS document_status), error_message = NULL, "
                             "processed_at = now(), updated_at = now() WHERE id = :d"),
                        {"st": final, "d": job.document_id})
        await queue.succeed(s, job.id)
        await s.commit()
    log.info("job_succeeded", document_status=final)
    await publish(Event("document.completed", str(job.org_id), {"document_id": str(job.document_id),
                                                                  "status": final}))
    return "succeeded"


async def run_once(worker_id: str | None = None) -> UUID | None:
    """Claim and run a single job (used by tests and the worker loop)."""
    wid = worker_id or default_worker_id()
    async with get_sessionmaker()() as s:
        job = await queue.claim(s, wid)
    if job is None:
        return None
    try:
        outcome = await run_job(job, wid)
        prom.JOB_OUTCOMES.labels({"queued": "retry"}.get(outcome, outcome)).inc()
    finally:
        structlog.contextvars.unbind_contextvars("job_id", "document_id", "org_id")
    return job.id


async def worker_loop(stop: asyncio.Event, worker_id: str | None = None) -> None:
    from app.modules.documents.retention import purge_expired
    from app.pipeline.model_cache import model_sync

    wid = worker_id or default_worker_id()
    settings = get_settings()
    last_recover = 0.0
    last_purge = time.monotonic()   # first purge one interval after start (keeps startup light)
    log.info("worker_started", worker_id=wid)
    while not stop.is_set():
        try:
            now = time.monotonic()
            if now - last_recover > 60:
                last_recover = now
                async with get_sessionmaker()() as s:
                    n = await queue.recover_stale(s)
                    prom.QUEUE_DEPTH.set(await queue.depth(s))
                if n:
                    log.warning("stale_jobs_recovered", count=n)
            interval = settings.retention_purge_interval_minutes * 60
            if interval > 0 and now - last_purge > interval:
                last_purge = now
                await purge_expired()
            # pick up model activations made in the API (registry = source of truth) before claiming work
            await model_sync.check()
            ran = await run_once(wid)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("worker_iteration_failed")
            ran = None
        if ran is None:
            try:
                await asyncio.wait_for(stop.wait(), timeout=settings.worker_poll_interval)
            except TimeoutError:
                pass
    log.info("worker_stopped", worker_id=wid)
