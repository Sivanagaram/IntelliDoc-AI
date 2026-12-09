"""Regression tests for the integration review: anomaly feature history, 'ocr' model task, org_settings passthrough,
reprocessing a failed document, risk stage without entities/fields."""
from __future__ import annotations

import math
import uuid

from conftest import drain_jobs, invoice_text, pdf, register, upload
from sqlalchemy import text


async def test_numeric_history_returns_persisted_feature_rows(client, fake_ml):
    from app.core.db import get_sessionmaker

    org = await register(client)
    other = await register(client)
    await drain_jobs()
    res = await upload(org, [("h1.pdf", pdf(invoice_text("INV-NH-1", total="100.00") + " x1")),
                             ("h2.pdf", pdf(invoice_text("INV-NH-2", total="300.00") + " x2"))])
    await drain_jobs()
    # a different org's invoice must never show up in this org's history
    await upload(other, [("o.pdf", pdf(invoice_text("INV-NH-O", total="9999.00") + " other"))])
    await drain_jobs()
    d1 = res["items"][0]["document_id"]
    async with get_sessionmaker()() as s:
        feats = (await s.execute(text("SELECT features FROM risk_assessments WHERE document_id=:d AND is_current"),
                                 {"d": d1})).scalar_one()
    assert feats["log_amount"] == math.log1p(100.0) and feats["is_weekend"] == 0.0
    assert "nan_dropped" not in feats  # NaN is stripped before JSONB storage

    res3 = await upload(org, [("h3.pdf", pdf(invoice_text("INV-NH-3", total="200.00") + " x3"))])
    await drain_jobs()
    log = fake_ml.history_log[-1]
    rows = log["numeric_history_rows"]
    assert len(rows) == 2
    assert all({"log_amount", "vendor_z", "is_weekend"} <= set(r) for r in rows)
    assert sorted(round(r["log_amount"], 6) for r in rows) == sorted(
        round(math.log1p(v), 6) for v in (100.0, 300.0))
    # vendor z-score computed from SQL history (mean 200 of 100/300) -> 0 for the third invoice
    async with get_sessionmaker()() as s:
        f3 = (await s.execute(text("SELECT features FROM risk_assessments WHERE document_id=:d AND is_current"),
                              {"d": res3["items"][0]["document_id"]})).scalar_one()
    assert f3["vendor_z"] == 0.0
    job = (await client.get(f"/jobs/{res3['items'][0]['job_id']}", headers=org.h)).json()
    risk_stage = next(st for st in job["stages"] if st["stage"] == "risk")
    assert risk_stage["metrics"]["features_stored"] is True


async def test_risk_stage_without_feature_helper(client, fake_ml, monkeypatch):
    """`risk_features` is optional (outside the Protocol): its absence must not break the stage."""
    from app.core.db import get_sessionmaker

    org = await register(client)
    await drain_jobs()
    monkeypatch.delattr(type(fake_ml), "risk_features")
    res = await upload(org, [("nf.pdf", pdf(invoice_text("INV-NF-1") + uuid.uuid4().hex))])
    await drain_jobs()
    doc = (await client.get(f"/documents/{res['items'][0]['document_id']}", headers=org.h)).json()
    assert doc["status"] == "completed" and doc["risk_level"] is not None
    async with get_sessionmaker()() as s:
        feats = (await s.execute(text("SELECT features FROM risk_assessments WHERE document_id=:d"),
                                 {"d": doc["id"]})).scalar_one()
    assert feats is None


async def test_model_task_ocr_and_tolerant_inventory_sync(app):
    from app.core.db import get_sessionmaker
    from app.modules.models_registry import service

    inv = [{"name": "paddle-ocr", "task": "ocr", "version": "3.4.0", "framework": "paddle"},
           {"name": "weird-model", "task": "telepathy", "version": "1.0.0", "framework": "x"},
           {"name": "doc-classifier-x", "task": "classifier", "version": "1.0.0", "framework": "sklearn"}]
    async with get_sessionmaker()() as s:
        added = await service.sync_inventory(s, inv)
        assert added == 2
        rows = (await s.execute(text("SELECT name, task::text, is_active FROM ml_models WHERE name = ANY(:n)"),
                                {"n": ["paddle-ocr", "weird-model", "doc-classifier-x"]})).all()
    assert sorted(rows) == [("doc-classifier-x", "classifier", True), ("paddle-ocr", "ocr", True)]
    async with get_sessionmaker()() as s:
        assert await service.sync_inventory(s, inv) == 0  # idempotent
        rev = (await s.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
    assert rev >= "0002"  # migration 0002 (ocr task) applied; later additive migrations may follow


async def test_org_settings_extras_reach_risk_context(client, fake_ml, monkeypatch):
    org = await register(client)
    r = await client.patch("/organization", json={"settings": {"today": "2026-01-15",
                                                               "allowed_jurisdictions": ["DE", "FR"]}},
                           headers=org.h)
    assert r.status_code == 200
    st = r.json()["settings"]
    assert st["today"] == "2026-01-15" and st["allowed_jurisdictions"] == ["DE", "FR"]
    assert st["review_threshold"] == 0.7
    seen: list[dict] = []
    orig = type(fake_ml).assess_risk

    def spy(self, ctx, rules):  # type: ignore[no-untyped-def]
        seen.append(dict(ctx.org_settings))
        return orig(self, ctx, rules)

    monkeypatch.setattr(type(fake_ml), "assess_risk", spy)
    await drain_jobs()
    await upload(org, [("t.pdf", pdf(invoice_text("INV-TD-1") + uuid.uuid4().hex))])
    await drain_jobs()
    assert seen and seen[-1]["today"] == "2026-01-15" and seen[-1]["allowed_jurisdictions"] == ["DE", "FR"]
    assert seen[-1]["llm_provider"] == "gemini"


async def test_failed_extract_then_full_reprocess(client, fake_ml):
    org = await register(client)
    await drain_jobs()
    res = await upload(org, [("fx.pdf", pdf(invoice_text("INV-FX-1") + uuid.uuid4().hex))])
    doc_id, job_id = res["items"][0]["document_id"], res["items"][0]["job_id"]
    fake_ml.fail_stage = "extract"
    try:
        await drain_jobs(10)
    finally:
        fake_ml.fail_stage = None
    job = (await client.get(f"/jobs/{job_id}", headers=org.h)).json()
    assert job["status"] == "failed" and job["attempts"] == 3
    st = {s["stage"]: s["status"] for s in job["stages"]}
    assert st["classify"] == "succeeded" and st["extract"] == "failed" and st["risk"] == "queued"
    doc = (await client.get(f"/documents/{doc_id}", headers=org.h)).json()
    assert doc["status"] == "failed" and "[extract]" in doc["error_message"]

    # risk alone tolerates a document with no entities/fields
    r = await client.post(f"/documents/{doc_id}/reprocess", json={"stages": ["risk"]}, headers=org.h)
    assert r.status_code == 202
    await drain_jobs()
    job2 = (await client.get(f"/jobs/{r.json()['id']}", headers=org.h)).json()
    assert job2["status"] == "succeeded"
    risk_metrics = job2["stages"][0]["metrics"]
    assert risk_metrics["fields"] == 0 and risk_metrics["entities"] == 0

    # full reprocess recovers the document
    r = await client.post(f"/documents/{doc_id}/reprocess", json={}, headers=org.h)
    assert r.status_code == 202 and len(r.json()["stages"]) == 7
    await drain_jobs()
    doc = (await client.get(f"/documents/{doc_id}", headers=org.h)).json()
    assert doc["status"] == "completed" and doc["error_message"] is None and doc["doc_type"] == "invoice"
    fields = (await client.get(f"/documents/{doc_id}/fields", headers=org.h)).json()["fields"]
    assert {f["key"] for f in fields} >= {"invoice_number", "invoice_total"}
    assert doc["summary"] is not None
