"""End-to-end pipeline with FakeMLService: all seven stages, then every read API on the results."""
from __future__ import annotations

import json
import uuid

from conftest import drain_jobs, invoice_text, pdf, register, upload
from sqlalchemy import text


def parse_sse(body: str) -> list[tuple[str, object]]:
    events = []
    for block in body.strip().split("\n\n"):
        ev, data = None, None
        for line in block.splitlines():
            if line.startswith("event: "):
                ev = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if ev:
            events.append((ev, data))
    return events


async def test_full_pipeline_writes_every_table(client, fake_ml):
    org = await register(client)
    await drain_jobs()
    res = await upload(org, [("inv.pdf", pdf(invoice_text("INV-E2E-1") + uuid.uuid4().hex))])
    doc_id, job_id = res["items"][0]["document_id"], res["items"][0]["job_id"]
    assert await drain_jobs() >= 1

    job = (await client.get(f"/jobs/{job_id}", headers=org.h)).json()
    assert job["status"] == "succeeded"
    assert [s["stage"] for s in job["stages"]] == ["preprocess", "ocr", "classify", "extract", "embed_index",
                                                   "risk", "summarize"]
    assert all(s["status"] == "succeeded" and s["progress_pct"] == 100 for s in job["stages"])

    from app.core.db import get_sessionmaker

    async with get_sessionmaker()() as s:
        counts = {}
        for table in ("document_pages", "document_classifications", "extracted_entities", "extracted_fields",
                      "document_chunks", "risk_assessments", "risk_findings", "document_summaries"):
            counts[table] = (await s.execute(text(f"SELECT count(*) FROM {table} WHERE document_id = :d"),
                                             {"d": doc_id})).scalar_one()
        mv = (await s.execute(text("SELECT stage::text, model_versions FROM job_stage_runs WHERE job_id=:j"),
                              {"j": job_id})).all()
        tsv = (await s.execute(text("SELECT full_text_tsv IS NOT NULL FROM documents WHERE id=:d"),
                               {"d": doc_id})).scalar_one()
    assert all(v >= 1 for v in counts.values()), counts
    assert dict(mv)["classify"] == {"fake-classifier": "1.0.0"}
    assert dict(mv)["embed_index"] == {"embedding": "fake-hash-64"}
    assert tsv is True

    doc = (await client.get(f"/documents/{doc_id}", headers=org.h)).json()
    assert doc["status"] == "completed" and doc["doc_type"] == "invoice"
    assert doc["classification_confidence"] == 0.93
    assert doc["risk_level"] == "low" and doc["risk_score"] == 15.0 and doc["open_findings"] == 1
    assert doc["summary"]["provider"] == "extractive" and doc["summary"]["content"].startswith("Summary:")
    assert doc["latest_job"]["id"] == job_id and doc["page_count"] == 1 and doc["language"] == "en"

    c = (await client.get(f"/documents/{doc_id}/classification", headers=org.h)).json()
    assert c["doc_type"] == "invoice" and c["is_manual"] is False and set(c["probabilities"]) >= {"invoice", "other"}
    ents = (await client.get(f"/documents/{doc_id}/entities", headers=org.h)).json()
    assert {e["label"] for e in ents} == {"IBAN", "EMAIL"} and all(e["page_number"] == 1 for e in ents)
    pii = (await client.get(f"/documents/{doc_id}/entities", params={"label": "IBAN"}, headers=org.h)).json()
    assert len(pii) == 1 and pii[0]["bbox"] == [0.1, 0.1, 0.5, 0.15]
    fields = (await client.get(f"/documents/{doc_id}/fields", headers=org.h)).json()
    assert fields["doc_type"] == "invoice" and [s["key"] for s in fields["schema"]][0] == "vendor_name"
    fv = {f["key"]: f["value"] for f in fields["fields"]}
    assert fv["invoice_number"] == "INV-E2E-1" and fv["invoice_total"] == 1500.0 and fv["invoice_date"] == "2026-11-01"
    risk = (await client.get(f"/documents/{doc_id}/risk", headers=org.h)).json()
    assert risk["level"] == "low" and risk["component_scores"]["rules"] == 15.0
    assert [f["code"] for f in risk["findings"]] == ["PII_EXPOSURE"]
    assert risk["findings"][0]["category"] == "pii" and risk["findings"][0]["evidence"][0]["page_number"] == 1
    summary = (await client.get(f"/documents/{doc_id}/summary", headers=org.h)).json()
    assert summary["kind"] == "executive" and "invoice_number" in summary["key_points"]
    # contract v1.1: the backend passes RAW text + redact=<org setting>; ML owns redaction. The local
    # extractive provider never redacts, so the audit flag is False even though redact_pii is on.
    call = next(c for c in reversed(fake_ml.genai_calls) if c["fn"] == "summarize" and "INV-E2E-1" in c["text"])
    assert call["redact"] is True and "DE89370400440532013000" in call["text"]
    llm = (await client.get("/audit-logs", params={"action": "llm.call"}, headers=org.h)).json()
    meta = llm["items"][0]["metadata"]
    assert llm["total"] >= 1 and meta["redacted"] is False and meta["redact_requested"] is True
    assert len(llm["items"][0]["metadata"]["prompt_sha256"]) == 64

    # SSE: finished job streams stage events, status and done
    r = await client.get(f"/jobs/{job_id}/events", params={"access_token": org.tokens["access_token"]})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(r.text)
    kinds = [e for e, _ in events]
    assert kinds.count("stage") == 7 and kinds[-2:] == ["status", "done"]
    assert events[-1][1] == {"job_id": job_id, "document_status": "completed"}


async def test_history_lookups_duplicate_and_bank_change(client, fake_ml):
    org = await register(client)
    await drain_jobs()
    await upload(org, [("first.pdf", pdf(invoice_text("INV-H-1", total="1000.00") + " A"))])
    await drain_jobs()
    await upload(org, [("second.pdf", pdf(invoice_text("INV-H-2", total="2000.00") + " B"))])
    await drain_jobs()
    # same number again + new IBAN -> duplicate number and bank change
    res = await upload(org, [("third.pdf", pdf(invoice_text("INV-H-1", iban="GB29NWBK60161331926819",
                                                            total="1000.00") + " C"))])
    third = res["items"][0]["document_id"]
    await drain_jobs()
    log = fake_ml.history_log[-1]
    assert len(log["dup_number"]) == 1
    assert log["bank_accounts"] == ["DE89370400440532013000"]
    assert log["amount_stats"]["n"] == 2.0 and log["amount_stats"]["mean"] == 1500.0
    assert log["numeric_history"] == 2
    assert log["near_duplicates"] and log["near_duplicates"][0][1] >= 0.97
    risk = (await client.get(f"/documents/{third}/risk", headers=org.h)).json()
    codes = {f["code"] for f in risk["findings"]}
    assert {"INV_DUP_NUMBER", "INV_BANK_CHANGED", "INV_DUP_CONTENT", "PII_EXPOSURE"} <= codes
    dup = next(f for f in risk["findings"] if f["code"] == "INV_DUP_NUMBER")
    assert dup["evidence"][0]["related_document_id"] == log["dup_number"][0]
    assert risk["level"] == "critical"  # 40+35+30+15 = 120 -> 100
    doc = (await client.get(f"/documents/{third}", headers=org.h)).json()
    assert doc["status"] == "needs_review" and doc["open_findings"] == 4


async def test_status_machine_needs_review_and_review_actions(client):
    org = await register(client)
    reviewer = await org.add_user("reviewer")
    await drain_jobs()
    res = await upload(org, [("low.pdf", pdf(f"Some unclear letter content {uuid.uuid4()}")),
                             ("crit.pdf", pdf(invoice_text("INV-C-1", extra="CRITICAL-FRAUD") + uuid.uuid4().hex)),
                             ("lowfield.pdf", pdf(invoice_text("INV-LF-1", extra="LOWCONF") + uuid.uuid4().hex))])
    low, crit, lowf = (i["document_id"] for i in res["items"])
    await drain_jobs()
    q = (await client.get("/review/queue", headers=reviewer)).json()
    reasons = {i["document"]["id"]: i["reasons"] for i in q["items"]}
    assert reasons[low] == ["low_class_conf"]
    assert "critical_risk" in reasons[crit]
    assert reasons[lowf] == ["low_field_conf"]
    q2 = (await client.get("/review/queue", params={"reason": "critical_risk"}, headers=reviewer)).json()
    assert [i["document"]["id"] for i in q2["items"]] == [crit]

    # manual reclassification -> new job for extract..summarize, keeps manual class
    r = await client.put(f"/documents/{low}/classification", json={"doc_type": "contract"}, headers=reviewer)
    assert r.status_code == 200 and r.json()["is_manual"] is True and r.json()["confidence"] == 1.0
    await drain_jobs()
    doc = (await client.get(f"/documents/{low}", headers=org.h)).json()
    assert doc["doc_type"] == "contract" and doc["status"] == "completed"
    assert [s["stage"] for s in doc["latest_job"]["stages"]] == ["extract", "embed_index", "risk", "summarize"]

    # field correction + entity add/delete
    r = await client.patch(f"/documents/{lowf}/fields/vendor_name", json={"value": "Acme Supplies Limited"},
                           headers=reviewer)
    assert r.status_code == 200 and r.json()["is_manual"] is True and r.json()["value"] == "Acme Supplies Limited"
    r = await client.patch(f"/documents/{lowf}/fields/invoice_total", json={"value": "abc"}, headers=reviewer)
    assert r.status_code == 422
    r = await client.post(f"/documents/{lowf}/entities", json={"label": "person", "text": "John Doe",
                                                                "page_number": 1}, headers=reviewer)
    assert r.status_code == 201 and r.json()["label"] == "PERSON" and r.json()["source"] == "manual"
    eid = r.json()["id"]
    assert (await client.delete(f"/documents/{lowf}/entities/{eid}", headers=reviewer)).status_code == 204
    # manual field survives a reprocess of extract
    await client.post(f"/documents/{lowf}/reprocess", json={"stages": ["extract"]}, headers=org.h)
    await drain_jobs()
    fields = (await client.get(f"/documents/{lowf}/fields", headers=org.h)).json()
    vendor = next(f for f in fields["fields"] if f["key"] == "vendor_name")
    assert vendor["value"] == "Acme Supplies Limited" and vendor["is_manual"] is True
    r = await client.post(f"/documents/{lowf}/review/complete", headers=reviewer)
    assert r.status_code == 200 and r.json()["status"] == "completed"

    # review export (admin)
    r = await client.post("/review/exports", json={"target_types": ["classification", "field", "entity"]},
                          headers=org.h)
    assert r.status_code == 201
    exp = r.json()
    assert exp["counts"] == {"classification": 1, "field": 1, "entity": 2}
    r = await client.get(f"/review/exports/{exp['export_id']}", headers=org.h)
    assert r.status_code == 200 and len(r.text.strip().splitlines()) == 4
    assert (await client.post("/review/exports", json={"target_types": ["field"]}, headers=reviewer)).status_code == 403


async def test_summarize_failure_does_not_fail_document(client, fake_ml):
    org = await register(client)
    await drain_jobs()
    res = await upload(org, [("s.pdf", pdf(invoice_text("INV-S-1") + uuid.uuid4().hex))])
    fake_ml.fail_stage = "summarize"
    try:
        await drain_jobs()
    finally:
        fake_ml.fail_stage = None
    job = (await client.get(f"/jobs/{res['items'][0]['job_id']}", headers=org.h)).json()
    assert job["status"] == "succeeded"
    assert job["stages"][-1]["stage"] == "summarize" and job["stages"][-1]["status"] == "failed"
    doc = (await client.get(f"/documents/{res['items'][0]['document_id']}", headers=org.h)).json()
    assert doc["status"] == "completed" and doc["summary"] is None
    sm = await client.get(f"/documents/{doc['id']}/summary", headers=org.h)
    assert sm.status_code == 404
    r = await client.post(f"/documents/{doc['id']}/summary", json={"kind": "executive"}, headers=org.h)
    assert r.status_code == 200 and r.json()["provider"] == "extractive"


async def test_findings_rules_and_explain(client):
    org = await register(client)
    reviewer = await org.add_user("reviewer")
    analyst = await org.add_user("analyst")
    await drain_jobs()
    res = await upload(org, [("f.pdf", pdf(invoice_text("INV-F-1") + uuid.uuid4().hex))])
    doc_id = res["items"][0]["document_id"]
    await drain_jobs()
    page = (await client.get("/risk/findings", params={"document_id": doc_id}, headers=org.h)).json()
    assert page["total"] == 1
    fnd = page["items"][0]
    assert fnd["document"]["filename"] == "f.pdf" and fnd["code"] == "PII_EXPOSURE"
    r = await client.patch(f"/risk/findings/{fnd['id']}", json={"status": "dismissed", "note": "known vendor"},
                           headers=reviewer)
    assert r.status_code == 200 and r.json()["status"] == "dismissed" and r.json()["status_by"]
    assert (await client.get("/risk/findings", params={"status": "open", "document_id": doc_id},
                             headers=org.h)).json()["total"] == 0
    # dismissal survives a risk re-run
    await client.post(f"/documents/{doc_id}/reprocess", json={"stages": ["risk"]}, headers=org.h)
    await drain_jobs()
    again = (await client.get("/risk/findings", params={"document_id": doc_id}, headers=org.h)).json()["items"][0]
    assert again["id"] != fnd["id"] and again["status"] == "dismissed"
    r = await client.post(f"/risk/findings/{again['id']}/explain", headers=org.h)
    assert r.status_code == 200 and "plain-language" in r.json()["explanation"]

    rules = (await client.get("/risk/rules", headers=analyst)).json()
    codes = {r["code"]: r for r in rules}
    assert {"INV_DUP_NUMBER", "PII_EXPOSURE"} <= set(codes) and codes["PII_EXPOSURE"]["org_id"] is None
    assert (await client.get("/risk/rules", headers=reviewer)).status_code == 403
    r = await client.post("/risk/rules/validate", json={"definition": {"bogus": 1}}, headers=org.h)
    assert r.json() == {"valid": False, "errors": ["definition must contain one of: all, any, not, field, expr"]}
    r = await client.post("/risk/rules", headers=org.h, json={
        "code": "BAD", "name": "x", "category": "fraud", "severity": "low", "definition": {"bogus": 1}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "RISK_RULE_INVALID"
    r = await client.post("/risk/rules", headers=org.h, json={
        "code": "MY_RULE", "name": "Mine", "category": "compliance", "applies_to": ["invoice"], "severity": "low",
        "weight": 2, "definition": {"all": [{"field": "iban", "op": "exists"}]}})
    assert r.status_code == 201 and r.json()["org_id"] is not None
    assert (await client.post("/risk/rules", headers=org.h, json={
        "code": "MY_RULE", "name": "Mine", "category": "compliance", "severity": "low",
        "definition": {"all": []}})).status_code == 409
    # patching a global rule creates an org override (copy-on-write)
    glob = codes["PII_EXPOSURE"]
    r = await client.patch(f"/risk/rules/{glob['id']}", json={"is_enabled": False}, headers=org.h)
    assert r.status_code == 200 and r.json()["id"] != glob["id"] and r.json()["is_enabled"] is False
    rules2 = {r["code"]: r for r in (await client.get("/risk/rules", headers=org.h)).json()}
    assert rules2["PII_EXPOSURE"]["org_id"] is not None and rules2["PII_EXPOSURE"]["is_enabled"] is False
    assert len([r for r in (await client.get("/risk/rules", params={"enabled": False}, headers=org.h)).json()]) == 1
    # dry-run test of a rule against a document
    r = await client.post(f"/risk/rules/{glob['id']}/test", json={"document_id": doc_id}, headers=org.h)
    assert r.status_code == 200 and r.json()["matched"] is True and r.json()["evidence"]
    # other orgs still see the global rule enabled
    other = await register(client)
    other_rules = {r["code"]: r for r in (await client.get("/risk/rules", headers=other.h)).json()}
    assert other_rules["PII_EXPOSURE"]["is_enabled"] is True and "MY_RULE" not in other_rules


async def test_search_similar_reindex_models(client):
    org = await register(client)
    await drain_jobs()
    res = await upload(org, [
        ("alpha.pdf", pdf(invoice_text("INV-S-A", vendor="Globex Heavy Industries") + " turbine maintenance")),
        ("beta.pdf", pdf(invoice_text("INV-S-B", vendor="Initech Software") + " license renewal")),
        ("gamma.pdf", pdf(f"Employment agreement between parties {uuid.uuid4()}"))])
    ids = [i["document_id"] for i in res["items"]]
    await drain_jobs()
    r = await client.post("/search", json={"query": "turbine maintenance Globex"}, headers=org.h)
    assert r.status_code == 200
    body = r.json()
    assert body["results"] and body["results"][0]["document"]["id"] == ids[0]
    hit = body["results"][0]
    assert hit["scores"]["dense"] > 0 and hit["scores"]["keyword"] > 0 and hit["highlights"]
    s, e = hit["highlights"][0]
    assert hit["snippet"][s:e].lower() in {"turbine", "maintenance", "globex"}
    assert hit["document"]["filename"] == "alpha.pdf" and hit["page_number"] == 1
    kw = (await client.post("/search", json={"query": "license", "mode": "keyword"}, headers=org.h)).json()
    assert [h["document"]["id"] for h in kw["results"]] == [ids[1]] and kw["results"][0]["scores"]["dense"] == 0.0
    sem = (await client.post("/search", json={"query": "agreement between parties", "mode": "semantic", "k": 1},
                             headers=org.h)).json()
    assert len(sem["results"]) == 1 and sem["results"][0]["document"]["id"] == ids[2]
    flt = (await client.post("/search", json={"query": "invoice", "filters": {"doc_types": ["contract"]}},
                             headers=org.h)).json()
    assert all(h["document"]["doc_type"] == "contract" for h in flt["results"])
    flt2 = (await client.post("/search", json={"query": "invoice", "filters": {"document_ids": [ids[1]]}},
                              headers=org.h)).json()
    assert {h["document"]["id"] for h in flt2["results"]} == {ids[1]}
    sim = (await client.get(f"/documents/{ids[0]}/similar", params={"k": 2}, headers=org.h)).json()
    assert sim["items"] and sim["items"][0]["document"]["id"] == ids[1]  # the other invoice is closest
    r = await client.post("/search/reindex", json={"document_ids": [ids[0]]}, headers=org.h)
    assert r.status_code == 202 and len(r.json()["job_ids"]) == 1
    await drain_jobs()
    after = (await client.post("/search", json={"query": "turbine"}, headers=org.h)).json()
    assert after["results"][0]["document"]["id"] == ids[0]
    from app.core.db import get_sessionmaker

    async with get_sessionmaker()() as s:  # old faiss ids removed, new ones assigned
        n = (await s.execute(text("SELECT count(*) FROM document_chunks WHERE document_id=:d"), {"d": ids[0]})).scalar()
    assert n == 1
    models = (await client.get("/models", headers=org.h)).json()
    names = {m["name"]: m for m in models}
    assert names["fake-classifier"]["is_active"] is True and names["fake-classifier"]["metrics"]["macro_f1"] == 0.91
    r = await client.post(f"/models/{names['fake-embedder']['id']}/activate", headers=org.h)
    assert r.status_code == 200 and r.json()["is_active"] is True
    assert len((await client.get("/models", params={"task": "embedding"}, headers=org.h)).json()) == 1


async def test_chat_sessions_and_streaming(client):
    org = await register(client)
    await drain_jobs()
    res = await upload(org, [("chat.pdf", pdf(invoice_text("INV-CH-1", vendor="Umbrella Corp") + " chemicals"))])
    doc_id = res["items"][0]["document_id"]
    await drain_jobs()
    r = await client.post("/chat/sessions", json={"document_ids": [doc_id]}, headers=org.h)
    assert r.status_code == 201
    sid = r.json()["id"]
    r = await client.post(f"/chat/sessions/{sid}/messages", json={"content": "Who is the vendor Umbrella?"},
                          headers=org.h)
    assert r.status_code == 200
    msg = r.json()
    assert msg["role"] == "assistant" and "[1]" in msg["content"]
    c0 = msg["citations"][0]
    assert c0["index"] == 1 and c0["document_id"] == doc_id and c0["filename"] == "chat.pdf"
    # citations always show the original text (any redaction happens inside ML, for external providers only)
    assert "DE89370400440532013000" in c0["snippet"]
    r = await client.post(f"/chat/sessions/{sid}/messages", json={"content": "What chemicals?", "stream": True},
                          headers=org.h)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(r.text)
    kinds = [e for e, _ in events]
    assert kinds[0] == "citations" and kinds[-1] == "done" and kinds.count("token") == 5
    assert "".join(d["delta"] for e, d in events if e == "token") == "Based on the documents [1]."
    done = events[-1][1]
    assert done["content"] == "Based on the documents [1]." and done["citations"][0]["index"] == 1
    detail = (await client.get(f"/chat/sessions/{sid}", headers=org.h)).json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant", "user", "assistant"]
    assert detail["title"] == "Who is the vendor Umbrella?"
    r = await client.post(f"/chat/messages/{done['id']}/feedback", json={"value": 1}, headers=org.h)
    assert r.status_code == 204
    assert (await client.post(f"/chat/messages/{done['id']}/feedback", json={"value": 3},
                              headers=org.h)).status_code == 422
    lst = (await client.get("/chat/sessions", headers=org.h)).json()
    assert lst["total"] == 1
    llm = (await client.get("/audit-logs", params={"action": "llm.call", "target_id": sid}, headers=org.h)).json()
    assert llm["total"] == 2
    assert (await client.delete(f"/chat/sessions/{sid}", headers=org.h)).status_code == 204
    assert (await client.get(f"/chat/sessions/{sid}", headers=org.h)).status_code == 404
