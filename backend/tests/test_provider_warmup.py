"""Streamed chat / explain record the provider that actually answered; API embedding warmup + /health/ready."""
from __future__ import annotations

import uuid

from conftest import drain_jobs, invoice_text, pdf, register, upload


async def _doc_and_session(client):
    org = await register(client)  # org llm_provider defaults to "gemini"; no API keys exist in tests
    await drain_jobs()
    await upload(org, [("p.pdf", pdf(invoice_text("INV-PV-1", vendor="Provider Test GmbH") + uuid.uuid4().hex))])
    await drain_jobs()
    sid = (await client.post("/chat/sessions", json={}, headers=org.h)).json()["id"]
    return org, sid


async def test_streamed_chat_records_resolved_provider(client, app):
    from sqlalchemy import text

    from app.core.db import get_sessionmaker

    org, sid = await _doc_and_session(client)
    r = await client.post(f"/chat/sessions/{sid}/messages", json={"content": "Provider Test vendor?", "stream": True},
                          headers=org.h)
    assert r.status_code == 200 and "event: done" in r.text
    async with get_sessionmaker()() as s:
        prov = (await s.execute(text("SELECT provider FROM chat_messages WHERE session_id=:s AND role='assistant'"),
                                {"s": sid})).scalar_one()
    assert prov == "extractive"  # resolved via intellidoc_ml.genai.providers.resolve_name (no keys)
    audit = (await client.get("/audit-logs", params={"action": "llm.call", "target_id": sid}, headers=org.h)).json()
    assert [a["metadata"]["provider"] for a in audit["items"]] == ["extractive"]
    assert audit["items"][0]["metadata"]["purpose"] == "chat.answer_stream"


async def test_provider_hook_on_ml_is_preferred(client, fake_ml, monkeypatch):
    from sqlalchemy import text

    from app.core.db import get_sessionmaker

    org, sid = await _doc_and_session(client)
    monkeypatch.setattr(type(fake_ml), "resolve_provider", lambda self, requested: "openai", raising=False)
    await client.post(f"/chat/sessions/{sid}/messages", json={"content": "hello", "stream": True}, headers=org.h)
    async with get_sessionmaker()() as s:
        prov = (await s.execute(text("SELECT provider FROM chat_messages WHERE session_id=:s AND role='assistant'"),
                                {"s": sid})).scalar_one()
    assert prov == "openai"


async def test_explain_and_summary_record_actual_provider(client):
    org, _ = await _doc_and_session(client)
    fid = (await client.get("/risk/findings", headers=org.h)).json()["items"][0]["id"]
    assert (await client.post(f"/risk/findings/{fid}/explain", headers=org.h)).status_code == 200
    audit = (await client.get("/audit-logs", params={"action": "llm.call", "target_id": fid}, headers=org.h)).json()
    assert audit["items"][0]["metadata"]["provider"] == "extractive"
    docs = (await client.get("/documents", headers=org.h)).json()["items"]
    for kind in ("executive", "risk_explanation"):
        r = await client.post(f"/documents/{docs[0]['id']}/summary", json={"kind": kind}, headers=org.h)
        assert r.status_code == 200 and r.json()["provider"] == "extractive", (kind, r.json())
    # non-streamed chat already uses AnswerResult.provider
    sid = (await client.post("/chat/sessions", json={}, headers=org.h)).json()["id"]
    await client.post(f"/chat/sessions/{sid}/messages", json={"content": "vendor"}, headers=org.h)
    audit = (await client.get("/audit-logs", params={"action": "llm.call", "target_id": sid}, headers=org.h)).json()
    assert audit["items"][0]["metadata"]["provider"] == "extractive"


async def test_api_embedding_warmup_reported_in_ready(client, fake_ml, monkeypatch):
    from app.core import ml as ml_mod
    from app.core.startup import warmup_api_ml

    monkeypatch.setitem(ml_mod.warm_state, "warm", False)
    r = (await client.get("/health/ready")).json()
    assert r["checks"]["ml"]["warm"] is False
    calls: list[list[str]] = []
    orig = type(fake_ml).embed

    def spy(self, texts):  # type: ignore[no-untyped-def]
        calls.append(list(texts))
        return orig(self, texts)

    monkeypatch.setattr(type(fake_ml), "embed", spy)
    secs = await warmup_api_ml()
    assert secs is not None and calls == [["warmup"]]
    r = (await client.get("/health/ready")).json()
    assert r["checks"]["ml"]["warm"] is True and r["checks"]["ml"]["warmup_error"] is None


async def test_api_warmup_failure_is_non_fatal(client, fake_ml, monkeypatch):
    from app.core import ml as ml_mod
    from app.core.startup import warmup_api_ml

    monkeypatch.setitem(ml_mod.warm_state, "warm", False)

    def boom(self, texts):  # type: ignore[no-untyped-def]
        raise RuntimeError("encoder download failed")

    monkeypatch.setattr(type(fake_ml), "embed", boom)
    assert await warmup_api_ml() is None
    ready = (await client.get("/health/ready"))
    assert ready.status_code == 200
    assert ready.json()["checks"]["ml"]["warm"] is False
    assert "encoder download failed" in ready.json()["checks"]["ml"]["warmup_error"]
    monkeypatch.setitem(ml_mod.warm_state, "error", None)
