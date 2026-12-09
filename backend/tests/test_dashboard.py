from __future__ import annotations

import uuid

from conftest import drain_jobs, invoice_text, pdf, register, upload
from sqlalchemy import text


async def test_dashboard_numbers_match_inserted_data(client):
    org = await register(client)
    await drain_jobs()
    res = await upload(org, [
        ("i1.pdf", pdf(invoice_text("INV-DB-1") + uuid.uuid4().hex)),
        ("i2.pdf", pdf(invoice_text("INV-DB-2", iban="", extra="no pii") + uuid.uuid4().hex)),
        ("c1.pdf", pdf(invoice_text("INV-DB-3", extra="CRITICAL-FRAUD") + uuid.uuid4().hex)),
        ("l1.pdf", pdf(f"Plain unclear letter {uuid.uuid4()}")),
        ("q1.pdf", pdf(f"still queued {uuid.uuid4()}")),
    ])
    queued_job = res["items"][4]["job_id"]
    from app.core.db import get_sessionmaker

    async with get_sessionmaker()() as s:  # keep the last one in the queue
        await s.execute(text("UPDATE processing_jobs SET run_after = now() + interval '1 day' WHERE id = :j"),
                        {"j": queued_job})
        await s.commit()
    await drain_jobs()

    async with get_sessionmaker()() as s:
        org_id = (await s.execute(text("SELECT org_id FROM documents WHERE id = :d"),
                                  {"d": res["items"][0]["document_id"]})).scalar_one()
        truth = (await s.execute(text(
            "SELECT count(*), count(*) FILTER (WHERE status='needs_review'), count(*) FILTER (WHERE status='failed'), "
            "avg(risk_score)::float8, count(*) FILTER (WHERE doc_type='invoice'), "
            "count(*) FILTER (WHERE doc_type='other'),"
            " count(*) FILTER (WHERE risk_level='critical'), count(*) FILTER (WHERE risk_level='low'),"
            " count(*) FILTER (WHERE processed_at IS NOT NULL) "
            "FROM documents WHERE org_id=:o AND deleted_at IS NULL"), {"o": org_id})).one()

    ov = (await client.get("/dashboard/overview", headers=org.h)).json()
    assert ov["documents_total"] == truth[0] == 5
    assert ov["needs_review"] == truth[1] == 2          # low-conf letter + critical invoice
    assert ov["failed"] == truth[2] == 0
    assert ov["avg_risk_score"] == round(truth[3], 2)
    assert ov["by_type"]["invoice"] == truth[4] == 3 and ov["by_type"]["other"] == truth[5] == 1
    assert ov["by_risk"]["critical"] == truth[6] == 1 and ov["by_risk"]["low"] == truth[7]
    assert ov["processed_today"] == truth[8] == 4
    assert set(ov["by_type"]) == {"invoice", "contract", "bank_statement", "id_document", "purchase_order",
                                  "insurance_claim", "receipt", "letter", "other"}

    trend = (await client.get("/dashboard/risk-trend", headers=org.h)).json()
    assert len(trend["buckets"]) == 31
    totals = {lv: sum(b[lv] for b in trend["buckets"]) for lv in ("low", "medium", "high", "critical")}
    assert totals["critical"] == 1 and sum(totals.values()) == 4
    assert trend["buckets"][-1]["critical"] == 1

    top = (await client.get("/dashboard/top-findings", params={"limit": 5}, headers=org.h)).json()["items"]
    counts = {i["code"]: i["count"] for i in top}
    assert counts["PII_EXPOSURE"] == 3 and counts["FRAUD_MARKER"] == 1
    assert top[0]["code"] == "PII_EXPOSURE"
    assert next(i for i in top if i["code"] == "FRAUD_MARKER")["severity"] == "critical"

    ph = (await client.get("/dashboard/pipeline-health", headers=org.h)).json()
    assert ph["queue_depth"] == 1 and ph["failed_24h"] == 0
    stages = {x["stage"] for x in ph["stage_latency"]}
    assert stages == {"preprocess", "ocr", "classify", "extract", "embed_index", "risk", "summarize"}
    assert all(x["p95_ms"] >= x["p50_ms"] >= 0 for x in ph["stage_latency"])

    # dismissing a finding removes it from the top-findings count; date range filters overview
    fid = (await client.get("/risk/findings", params={"severity": "critical"}, headers=org.h)).json()["items"][0]["id"]
    await client.patch(f"/risk/findings/{fid}", json={"status": "dismissed"}, headers=org.h)
    top2 = (await client.get("/dashboard/top-findings", headers=org.h)).json()["items"]
    assert "FRAUD_MARKER" not in {i["code"] for i in top2}
    ov2 = (await client.get("/dashboard/overview", params={"from": "2999-01-01T00:00:00Z"}, headers=org.h)).json()
    assert ov2["documents_total"] == 0 and ov2["avg_risk_score"] is None
