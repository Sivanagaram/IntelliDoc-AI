"""Final QA round: ML-owned redaction (contract v1.1), model hot-reload, retention purge, /metrics."""
from __future__ import annotations

import socket
import urllib.request
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from conftest import drain_jobs, invoice_text, pdf, register, upload
from sqlalchemy import text

IBAN = "DE89370400440532013000"


async def _processed_doc(client, org, number: str) -> str:
    await drain_jobs()
    res = await upload(org, [(f"{number}.pdf", pdf(invoice_text(number) + uuid.uuid4().hex))])
    await drain_jobs()
    return res["items"][0]["document_id"]


def _calls(fake_ml, fn: str, start: int) -> list[dict]:
    return [c for c in fake_ml.genai_calls[start:] if c["fn"] == fn]


# --------------------------------------------------------------------------- 1) redaction ownership
@pytest.mark.parametrize("redact_pii", [True, False])
async def test_raw_text_and_redact_flag_passed_to_every_genai_call(client, fake_ml, redact_pii):
    org = await register(client)
    await client.patch("/organization", json={"settings": {"redact_pii": redact_pii}}, headers=org.h)
    start = len(fake_ml.genai_calls)
    doc_id = await _processed_doc(client, org, f"INV-RD-{int(redact_pii)}")
    # summarize stage
    [summ] = [c for c in _calls(fake_ml, "summarize", start) if f"INV-RD-{int(redact_pii)}" in c["text"]]
    assert summ["redact"] is redact_pii and IBAN in summ["text"]       # RAW text, never pre-redacted
    # summary regenerate + risk_explanation kind (explain_finding)
    assert (await client.post(f"/documents/{doc_id}/summary", json={"kind": "executive"},
                              headers=org.h)).status_code == 200
    assert (await client.post(f"/documents/{doc_id}/summary", json={"kind": "risk_explanation"},
                              headers=org.h)).status_code == 200
    # explain endpoint
    fid = (await client.get("/risk/findings", params={"document_id": doc_id}, headers=org.h)).json()["items"][0]["id"]
    assert (await client.post(f"/risk/findings/{fid}/explain", headers=org.h)).status_code == 200
    # chat plain + stream
    sid = (await client.post("/chat/sessions", json={"document_ids": [doc_id]}, headers=org.h)).json()["id"]
    await client.post(f"/chat/sessions/{sid}/messages", json={"content": "which IBAN?"}, headers=org.h)
    await client.post(f"/chat/sessions/{sid}/messages", json={"content": "which IBAN?", "stream": True},
                      headers=org.h)
    for fn in ("summarize", "explain_finding", "answer", "answer_stream"):
        calls = _calls(fake_ml, fn, start)
        assert calls and all(c["redact"] is redact_pii for c in calls), fn
    assert IBAN in _calls(fake_ml, "answer", start)[-1]["text"]
    assert IBAN in _calls(fake_ml, "answer_stream", start)[-1]["text"]
    # local extractive provider -> nothing left the process -> audit redacted=False, redact_requested=setting
    logs = (await client.get("/audit-logs", params={"action": "llm.call", "limit": 100}, headers=org.h)).json()
    assert logs["items"] and all(a["metadata"]["redacted"] is False for a in logs["items"])
    assert all(a["metadata"]["redact_requested"] is redact_pii for a in logs["items"]
               if "redact_requested" in a["metadata"])


@pytest.mark.parametrize("redact_pii,expected", [(True, True), (False, False)])
async def test_audit_redacted_flag_for_external_provider(client, fake_ml, monkeypatch, redact_pii, expected):
    monkeypatch.setattr(fake_ml, "provider_name", "gemini")
    org = await register(client)
    await client.patch("/organization", json={"settings": {"redact_pii": redact_pii}}, headers=org.h)
    doc_id = await _processed_doc(client, org, f"INV-EX-{int(redact_pii)}")
    sid = (await client.post("/chat/sessions", json={"document_ids": [doc_id]}, headers=org.h)).json()["id"]
    await client.post(f"/chat/sessions/{sid}/messages", json={"content": "vendor?"}, headers=org.h)
    await client.post(f"/chat/sessions/{sid}/messages", json={"content": "vendor?", "stream": True}, headers=org.h)
    logs = (await client.get("/audit-logs", params={"action": "llm.call", "limit": 100}, headers=org.h)).json()
    metas = [a["metadata"] for a in logs["items"]]
    assert {m["purpose"] for m in metas} >= {"summary.executive", "chat.answer", "chat.answer_stream"}
    assert all(m["provider"] == "gemini" and m["redacted"] is expected for m in metas)


# --------------------------------------------------------------------------- 2) model hot-reload
async def _model_id(name: str, version: str) -> str:
    from app.core.db import get_sessionmaker

    async with get_sessionmaker()() as s:
        return str((await s.execute(text("SELECT id FROM ml_models WHERE name=:n AND version=:v"),
                                    {"n": name, "v": version})).scalar_one())


async def _insert_model(name: str, version: str, active: bool = False) -> str:
    from app.core.db import get_sessionmaker

    async with get_sessionmaker()() as s:
        mid = (await s.execute(text(
            "INSERT INTO ml_models (name, task, version, framework, artifact_uri, is_active) "
            "VALUES (:n, 'classifier', :v, 'sklearn', 'x', :a) RETURNING id"),
            {"n": name, "v": version, "a": active})).scalar_one()
        await s.commit()
    return str(mid)


async def _active(name: str) -> list[str]:
    from app.core.db import get_sessionmaker

    async with get_sessionmaker()() as s:
        return list((await s.execute(text("SELECT version FROM ml_models WHERE name=:n AND is_active"),
                                     {"n": name})).scalars())


async def test_activate_reloads_model_and_rolls_back_on_failure(client, fake_ml):
    org = await register(client)
    name = f"clf-{uuid.uuid4().hex[:6]}"
    await _insert_model(name, "1.0.0", active=True)
    good = await _insert_model(name, "2.0.0")
    bad = await _insert_model(name, "broken-3.0.0")
    r = await client.post(f"/models/{good}/activate", headers=org.h)
    assert r.status_code == 200 and r.json()["is_active"] is True
    assert (name, "2.0.0") in fake_ml.reloads and await _active(name) == ["2.0.0"]
    r = await client.post(f"/models/{bad}/activate", headers=org.h)
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "MODEL_RELOAD_FAILED" and "not found" in err["details"]["error"]
    assert await _active(name) == ["2.0.0"]           # activation rolled back
    logs = (await client.get("/audit-logs", params={"action": "models.activate"}, headers=org.h)).json()
    assert [a["metadata"]["version"] for a in logs["items"]] == ["2.0.0"]


async def _set_active(s, name: str, version: str) -> None:
    # two statements: the partial unique index ux_models_active is checked per row
    await s.execute(text("UPDATE ml_models SET is_active = false WHERE name = :n"), {"n": name})
    await s.execute(text("UPDATE ml_models SET is_active = true WHERE name = :n AND version = :v"),
                    {"n": name, "v": version})


async def test_worker_model_sync_picks_up_registry_activation(app, fake_ml):
    from app.core.db import get_sessionmaker
    from app.pipeline.model_cache import ModelSync

    name = f"clf-{uuid.uuid4().hex[:6]}"
    await _insert_model(name, "1.0.0", active=True)
    sync = ModelSync()
    first = await sync.check(force=True)               # not loaded in this "process" yet -> reload
    assert (name, "1.0.0") in first
    assert await sync.check(force=True) == []          # idempotent
    # an admin in the API process activates 2.0.0 (only the DB changes from this process' view)
    await _insert_model(name, "2.0.0")
    async with get_sessionmaker()() as s:
        await _set_active(s, name, "2.0.0")
        await s.commit()
    assert await sync.check(force=True) == [(name, "2.0.0")]
    # a version whose artefact is missing is logged once and not retried in a loop
    await _insert_model(name, "broken-9")
    async with get_sessionmaker()() as s:
        await _set_active(s, name, "broken-9")
        await s.commit()
    assert await sync.check(force=True) == []
    assert (name, "broken-9") in sync.failed
    assert await sync.check(force=True) == []
    async with get_sessionmaker()() as s:  # leave the registry consistent
        await _set_active(s, name, "2.0.0")
        await s.commit()


# --------------------------------------------------------------------------- 3) retention purge
async def test_retention_purge(client, fake_ml):
    from app.core.db import get_sessionmaker
    from app.core.storage import get_storage
    from app.modules.documents.retention import purge_expired

    org = await register(client)
    other = await register(client)
    await client.patch("/organization", json={"settings": {"retention_days": 7}}, headers=org.h)
    old = await _processed_doc(client, org, "INV-RET-OLD")
    fresh = await _processed_doc(client, org, "INV-RET-FRESH")
    alive = await _processed_doc(client, org, "INV-RET-ALIVE")
    other_doc = await _processed_doc(client, other, "INV-RET-OTHER")   # other org: default 30 days
    for d, h in ((old, org.h), (fresh, org.h), (other_doc, other.h)):
        assert (await client.delete(f"/documents/{d}", headers=h)).status_code == 204
    async with get_sessionmaker()() as s:
        await s.execute(text("UPDATE documents SET deleted_at = now() - interval '8 days' WHERE id = :d"), {"d": old})
        await s.execute(text("UPDATE documents SET deleted_at = now() - interval '8 days' WHERE id = :d"),
                        {"d": other_doc})   # 8 < 30 -> kept
        await s.commit()
        row =(await s.execute(text("SELECT org_id::text, storage_key FROM documents WHERE id=:d"), {"d": old})).one()
        fids = [int(x) for x in (await s.execute(text("SELECT faiss_id FROM document_chunks WHERE document_id=:d"),
                                                 {"d": old})).scalars()]
        pages = list((await s.execute(text("SELECT image_key FROM document_pages WHERE document_id=:d"),
                                      {"d": old})).scalars())
    org_id, storage_key = row
    storage = get_storage()
    assert fids and all(f in fake_ml.indexes[org_id] for f in fids)
    assert storage.exists(storage_key) and pages and all(storage.exists(k) for k in pages)

    dry = await purge_expired(dry_run=True)
    assert old in {c["document_id"] for c in dry["candidates"]}
    assert not {fresh, alive, other_doc} & {c["document_id"] for c in dry["candidates"]}

    res = await purge_expired()
    purged_ids = {d["document_id"] for d in res["documents"]}
    assert old in purged_ids and not {fresh, alive, other_doc} & purged_ids
    mine = next(d for d in res["documents"] if d["document_id"] == old)
    assert mine["faiss_ids_removed"] == len(fids) and mine["files_removed"] >= 2 and mine["pages"] == 1
    assert not any(f in fake_ml.indexes[org_id] for f in fids)                      # FAISS ids removed
    assert not storage.exists(storage_key) and not any(storage.exists(k) for k in pages)  # files removed
    assert not storage.exists(f"{org_id}/vectors/{old}.npy")
    async with get_sessionmaker()() as s:
        for table, col in (("documents", "id"), ("document_pages", "document_id"), ("document_chunks", "document_id"),
                           ("risk_findings", "document_id"), ("processing_jobs", "document_id")):
            n = (await s.execute(text(f"SELECT count(*) FROM {table} WHERE {col} = :d"), {"d": old})).scalar_one()
            assert n == 0, table
        kept = (await s.execute(text("SELECT count(*) FROM documents WHERE id = ANY(:ids)"),
                                {"ids": [uuid.UUID(x) for x in (fresh, alive, other_doc)]})).scalar_one()
    assert kept == 3
    logs = (await client.get("/audit-logs", params={"action": "document.purged"}, headers=org.h)).json()["items"]
    assert len(logs) == 1 and logs[0]["target_id"] == old and logs[0]["metadata"]["chunks"] == len(fids)
    # idempotent
    again = await purge_expired()
    assert old not in {d["document_id"] for d in again["documents"]}
    # later, the fresh one expires too (time override)
    later = await purge_expired(now=datetime.now(UTC) + timedelta(days=8))
    assert fresh in {d["document_id"] for d in later["documents"]}
    assert other_doc not in {d["document_id"] for d in later["documents"]}   # 16 < 30 days


# --------------------------------------------------------------------------- 4) /metrics
async def test_metrics_endpoint_and_access_control(app, client, monkeypatch):
    from app.core.config import get_settings

    org = await register(client)
    doc_id = await _processed_doc(client, org, "INV-MET-1")
    await client.get(f"/documents/{doc_id}", headers=org.h)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as local:
        r = await local.get("/metrics")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    body = r.text
    assert 'intellidoc_http_requests_total{method="GET",route="/api/v1/documents/{document_id}",status="200"}' in body
    assert "intellidoc_http_request_duration_seconds_bucket" in body
    assert 'intellidoc_pipeline_stage_duration_seconds_count{stage="ocr",status="succeeded"}' in body
    assert 'intellidoc_pipeline_jobs_total{outcome="succeeded"}' in body
    assert "intellidoc_queue_depth" in body
    assert 'intellidoc_ml_call_duration_seconds_count{fn="classify"}' in body
    assert 'intellidoc_llm_calls_total{provider="extractive",purpose="summary.executive"}' in body

    remote = httpx.ASGITransport(app=app, client=("10.1.2.3", 4321))
    async with httpx.AsyncClient(transport=remote, base_url="http://test") as rc:
        r = await rc.get("/metrics")
        assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN"
        monkeypatch.setattr(get_settings(), "metrics_token", "s3cret-metrics-token")
        assert (await rc.get("/metrics")).status_code == 403
        assert (await rc.get("/metrics", headers={"Authorization": "Bearer wrong"})).status_code == 403
        r = await rc.get("/metrics", headers={"Authorization": "Bearer s3cret-metrics-token"})
        assert r.status_code == 200 and "intellidoc_http_requests_total" in r.text
    # with a token configured, localhost also needs it
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as local:
        assert (await local.get("/metrics")).status_code == 403


def test_worker_metrics_exporter():
    from app.core.metrics import start_worker_exporter

    assert start_worker_exporter(0) is False
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    assert start_worker_exporter(port) is True
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/metrics", timeout=5) as resp:
        assert b"intellidoc_pipeline_jobs_total" in resp.read()
