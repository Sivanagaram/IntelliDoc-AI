"""PostgresJobQueue: `processing_jobs` claimed with SELECT ... FOR UPDATE SKIP LOCKED.

- claim(): atomically moves the highest-priority runnable job to `running`, bumps attempts, sets lock owner.
- heartbeat(): refreshes locked_at so long jobs aren't treated as stale.
- fail(): exponential backoff re-queue until max_attempts, then `failed`.
- recover_stale(): re-queues `running` jobs whose lock is older than the stale threshold (crashed worker).
Lower `priority` value = runs first.
"""
from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings


@dataclass(frozen=True)
class ClaimedJob:
    id: UUID
    org_id: UUID
    document_id: UUID
    stages: list[str]
    attempts: int
    max_attempts: int


class PostgresJobQueue:
    async def claim(self, s: AsyncSession, worker_id: str) -> ClaimedJob | None:
        row = (await s.execute(text("""
            UPDATE processing_jobs j
               SET status = 'running', locked_by = :w, locked_at = now(), attempts = j.attempts + 1, error = NULL
             WHERE j.id = (
                   SELECT id FROM processing_jobs
                    WHERE status = 'queued' AND run_after <= now()
                    ORDER BY priority, run_after, created_at
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1)
         RETURNING j.id, j.org_id, j.document_id, j.stages::text[] AS stages, j.attempts, j.max_attempts
        """), {"w": worker_id})).mappings().first()
        await s.commit()
        if row is None:
            return None
        return ClaimedJob(id=row["id"], org_id=row["org_id"], document_id=row["document_id"],
                          stages=list(row["stages"]), attempts=row["attempts"], max_attempts=row["max_attempts"])

    async def heartbeat(self, s: AsyncSession, job_id: UUID, worker_id: str) -> str | None:
        """Refresh the lock. Returns the current job status (e.g. 'cancelled' tells the worker to stop)."""
        st = (await s.execute(text("""
            UPDATE processing_jobs SET locked_at = now()
             WHERE id = :id AND locked_by = :w
         RETURNING status::text
        """), {"id": job_id, "w": worker_id})).scalar_one_or_none()
        await s.commit()
        return st

    async def succeed(self, s: AsyncSession, job_id: UUID) -> None:
        await s.execute(text("""
            UPDATE processing_jobs SET status = 'succeeded', finished_at = now(), locked_by = NULL, locked_at = NULL
             WHERE id = :id AND status = 'running'
        """), {"id": job_id})

    async def fail(self, s: AsyncSession, job_id: UUID, error: str) -> bool:
        """Returns True when the job will be retried, False when it is permanently failed."""
        base = get_settings().worker_backoff_base_seconds
        st = (await s.execute(text("""
            UPDATE processing_jobs
               SET status = CASE WHEN attempts < max_attempts THEN 'queued'::job_status ELSE 'failed'::job_status END,
                   run_after = CASE WHEN attempts < max_attempts
                                    THEN now() + make_interval(secs => :base * power(2, attempts - 1))
                                    ELSE run_after END,
                   finished_at = CASE WHEN attempts < max_attempts THEN NULL ELSE now() END,
                   error = :err, locked_by = NULL, locked_at = NULL
             WHERE id = :id AND status = 'running'
         RETURNING status::text
        """), {"id": job_id, "err": error[:4000], "base": base})).scalar_one_or_none()
        return st == "queued"

    async def recover_stale(self, s: AsyncSession, stale_seconds: int | None = None) -> int:
        secs = stale_seconds if stale_seconds is not None else get_settings().worker_stale_lock_seconds
        res = await s.execute(text("""
            UPDATE processing_jobs
               SET status = CASE WHEN attempts < max_attempts THEN 'queued'::job_status ELSE 'failed'::job_status END,
                   finished_at = CASE WHEN attempts < max_attempts THEN NULL ELSE now() END,
                   error = coalesce(error, 'worker lock expired (stale)'),
                   locked_by = NULL, locked_at = NULL, run_after = now()
             WHERE status = 'running' AND locked_at < now() - make_interval(secs => :secs)
         RETURNING id
        """), {"secs": secs})
        n = len(res.all())
        await s.commit()
        return n

    async def depth(self, s: AsyncSession, org_id: UUID | None = None) -> int:
        q = "SELECT count(*) FROM processing_jobs WHERE status = 'queued'"
        params: dict[str, object] = {}
        if org_id:
            q += " AND org_id = :org"
            params["org"] = org_id
        return int((await s.execute(text(q), params)).scalar_one())


queue = PostgresJobQueue()
