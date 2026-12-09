from __future__ import annotations

import asyncio
import uuid

from conftest import drain_jobs, pdf, register, upload
from sqlalchemy import text


async def _job_ids(n_docs: int, client) -> tuple[object, list[str]]:
    org = await register(client)
    res = await upload(org, [(f"q{i}.pdf", pdf(f"queue doc {i} {uuid.uuid4()}")) for i in range(n_docs)])
    return org, [i["job_id"] for i in res["items"]]


async def test_two_concurrent_claimers_never_double_claim(client):
    from app.core.db import get_sessionmaker
    from app.pipeline.queue import queue

    await drain_jobs()
    _, job_ids = await _job_ids(6, client)
    claimed: dict[str, list[str]] = {"w1": [], "w2": []}
    barrier = asyncio.Barrier(2)

    async def claimer(name: str) -> None:
        await barrier.wait()
        while True:
            async with get_sessionmaker()() as s:
                job = await queue.claim(s, name)
            if job is None:
                return
            claimed[name].append(str(job.id))
            await asyncio.sleep(0)

    await asyncio.gather(claimer("w1"), claimer("w2"))
    all_claimed = claimed["w1"] + claimed["w2"]
    assert len(all_claimed) == len(set(all_claimed)), "a job was claimed twice"
    assert set(job_ids) <= set(all_claimed)
    async with get_sessionmaker()() as s:
        rows = (await s.execute(text("SELECT id::text, status::text, attempts, locked_by FROM processing_jobs "
                                     "WHERE id::text = ANY(:ids)"), {"ids": job_ids})).all()
    assert all(r[1] == "running" and r[2] == 1 and r[3] in ("w1", "w2") for r in rows)
    # put them back so the rest of the suite can drain them
    async with get_sessionmaker()() as s:
        await s.execute(text("UPDATE processing_jobs SET status='queued', attempts=0, locked_by=NULL "
                             "WHERE id::text = ANY(:ids)"), {"ids": all_claimed})
        await s.commit()
    await drain_jobs()


async def test_stale_lock_recovery_and_backoff(client):
    from app.core.db import get_sessionmaker
    from app.pipeline.queue import queue

    await drain_jobs()
    _, job_ids = await _job_ids(1, client)
    jid = job_ids[0]
    async with get_sessionmaker()() as s:
        job = await queue.claim(s, "crashed-worker")
        assert str(job.id) == jid
        await s.execute(text("UPDATE processing_jobs SET locked_at = now() - interval '2 hours' WHERE id = :id"),
                        {"id": job.id})
        await s.commit()
        n = await queue.recover_stale(s, stale_seconds=3600)
        assert n == 1
        st = (await s.execute(text("SELECT status::text, locked_by FROM processing_jobs WHERE id=:id"),
                              {"id": job.id})).one()
        assert st == ("queued", None)
        # fail with retries remaining -> queued with backoff; exhausting attempts -> failed
        job = await queue.claim(s, "w")
        assert await queue.fail(s, job.id, "transient") is True
        await s.commit()
        await s.execute(text("UPDATE processing_jobs SET attempts = max_attempts - 1 WHERE id=:id"), {"id": job.id})
        await s.commit()
        job = await queue.claim(s, "w")
        assert await queue.fail(s, job.id, "permanent") is False
        await s.commit()
        st = (await s.execute(text("SELECT status::text, error, finished_at IS NOT NULL FROM processing_jobs "
                                   "WHERE id=:id"), {"id": job.id})).one()
        assert st == ("failed", "permanent", True)


async def test_retry_then_fail_marks_document_failed(client, fake_ml):
    org = await register(client)
    await drain_jobs()
    res = await upload(org, [("boom.pdf", pdf(f"will fail {uuid.uuid4()}"))])
    doc_id, job_id = res["items"][0]["document_id"], res["items"][0]["job_id"]
    fake_ml.fail_stage = "preprocess"
    try:
        await drain_jobs(10)
    finally:
        fake_ml.fail_stage = None
    job = (await client.get(f"/jobs/{job_id}", headers=org.h)).json()
    assert job["status"] == "failed" and job["attempts"] == 3
    assert job["stages"][0]["status"] == "failed"
    doc = (await client.get(f"/documents/{doc_id}", headers=org.h)).json()
    assert doc["status"] == "failed" and "preprocess" in doc["error_message"]


async def test_cancel_queued_job(client):
    org = await register(client)
    await drain_jobs()
    res = await upload(org, [("c.pdf", pdf(f"cancel me {uuid.uuid4()}"))])
    job_id, doc_id = res["items"][0]["job_id"], res["items"][0]["document_id"]
    r = await client.post(f"/jobs/{job_id}/cancel", headers=org.h)
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert (await client.post(f"/jobs/{job_id}/cancel", headers=org.h)).status_code == 409
    doc = (await client.get(f"/documents/{doc_id}", headers=org.h)).json()
    assert doc["status"] == "uploaded"
    jobs = (await client.get("/jobs", params={"status": "cancelled"}, headers=org.h)).json()
    assert jobs["total"] == 1
