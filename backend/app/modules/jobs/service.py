"""JobScheduler implementation + Job read models."""
from __future__ import annotations

from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.enums import STAGE_ORDER, StageKey
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.repository import TenantScopedRepository
from app.modules.jobs.models import JobStageRun, ProcessingJob
from app.modules.jobs.schemas import Job, StageRun


class JobRepo(TenantScopedRepository[ProcessingJob]):
    model = ProcessingJob


def normalize_stages(stages: list[str] | None) -> list[str]:
    if not stages:
        return [s.value for s in STAGE_ORDER]
    bad = [x for x in stages if x not in StageKey.__members__]
    if bad:
        raise ValidationFailed("Unknown stage(s)", details={"stages": bad})
    wanted = set(stages)
    return [s.value for s in STAGE_ORDER if s.value in wanted]


async def enqueue(s: AsyncSession, org_id: UUID, document_id: UUID, stages: list[str] | None,
                  requested_by: UUID | None = None, priority: int = 5) -> UUID:
    job = ProcessingJob(org_id=org_id, document_id=document_id, stages=normalize_stages(stages),
                        priority=priority, requested_by=requested_by, status="queued")
    JobRepo(s, org_id).add(job)
    await s.flush()
    return job.id


async def has_active_job(s: AsyncSession, org_id: UUID, document_id: UUID) -> bool:
    n = (await s.execute(text("SELECT count(*) FROM processing_jobs WHERE org_id=:o AND document_id=:d "
                              "AND status IN ('queued','running')"), {"o": org_id, "d": document_id})).scalar_one()
    return bool(n)


async def to_job_out(s: AsyncSession, job: ProcessingJob) -> Job:
    runs = {r.stage: r for r in (await s.execute(select(JobStageRun).where(JobStageRun.job_id == job.id))).scalars()}
    stages: list[StageRun] = []
    for st in job.stages:
        r = runs.get(st)
        if r is None:
            stages.append(StageRun(stage=StageKey(st), status="queued", progress_pct=0, message=None,
                                   started_at=None, finished_at=None, metrics={}))
        else:
            stages.append(StageRun.model_validate(r))
    return Job(id=job.id, document_id=job.document_id, status=job.status, stages=stages,
               attempts=job.attempts, error=job.error, created_at=job.created_at, finished_at=job.finished_at)


async def get_job(s: AsyncSession, org_id: UUID, job_id: UUID) -> ProcessingJob:
    job = await JobRepo(s, org_id).get(job_id)
    if job is None:
        raise NotFound("Job not found", code="JOB_NOT_FOUND")
    return job


async def latest_job_out(s: AsyncSession, org_id: UUID, document_id: UUID) -> Job | None:
    repo = JobRepo(s, org_id)
    job = (await s.execute(repo.select().where(ProcessingJob.document_id == document_id)
                           .order_by(ProcessingJob.created_at.desc()).limit(1))).scalar_one_or_none()
    return await to_job_out(s, job) if job else None


async def cancel(s: AsyncSession, org_id: UUID, job_id: UUID) -> ProcessingJob:
    job = await get_job(s, org_id, job_id)
    if job.status not in ("queued", "running"):
        raise Conflict(f"Job is already {job.status}", code="JOB_NOT_CANCELLABLE")
    was_queued = job.status == "queued"
    job.status = "cancelled"
    await s.execute(text("UPDATE processing_jobs SET status='cancelled', finished_at=now() WHERE id=:id"),
                    {"id": job.id})
    if was_queued:
        # nothing ran: restore a sensible document status
        await s.execute(text("""
            UPDATE documents SET status = CASE WHEN processed_at IS NULL THEN 'uploaded'::document_status
                                               ELSE 'completed'::document_status END, updated_at = now()
             WHERE id = :d AND status = 'queued'"""), {"d": job.document_id})
    await s.commit()
    await s.refresh(job)
    return job
