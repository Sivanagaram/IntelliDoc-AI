from __future__ import annotations

import io
import uuid

from conftest import drain_jobs, invoice_text, pdf, register, upload


def png_bytes() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buf, format="PNG")
    return buf.getvalue()


async def test_upload_validation_and_dedup(client):
    org = await register(client)
    a = pdf(invoice_text("INV-D1"))
    res = await upload(org, [("a.pdf", a), ("again.pdf", a), ("evil.exe", b"MZ\x90\x00binary"),
                             ("empty.pdf", b""), ("img.png", png_bytes())], tags="finance, q4,finance")
    items = res["items"]
    assert [i["status"] for i in items] == ["queued", "duplicate", "rejected", "rejected", "queued"]
    assert items[0]["job_id"] and items[0]["document_id"]
    assert items[1]["duplicate_of"] == items[0]["document_id"]
    assert items[2]["error"] == "UNSUPPORTED_MEDIA_TYPE" and items[2]["document_id"] is None
    assert items[3]["error"] == "EMPTY_FILE"
    # dedup across requests too
    res2 = await upload(org, [("copy.pdf", a)])
    assert res2["items"][0]["status"] == "duplicate"
    assert res2["items"][0]["duplicate_of"] == items[0]["document_id"]
    doc = (await client.get(f"/documents/{items[0]['document_id']}", headers=org.h)).json()
    assert doc["tags"] == ["finance", "q4"] and doc["mime_type"] == "application/pdf"
    assert doc["status"] == "queued" and doc["latest_job"]["status"] == "queued"
    assert len(doc["latest_job"]["stages"]) == 7
    img = (await client.get(f"/documents/{items[4]['document_id']}", headers=org.h)).json()
    assert img["mime_type"] == "image/png"
    # same bytes in another org is NOT a duplicate
    other = await register(client)
    res3 = await upload(other, [("a.pdf", a)])
    assert res3["items"][0]["status"] == "queued"


async def test_upload_requires_files_and_limits(client):
    org = await register(client)
    r = await client.post("/documents", headers=org.h, data={"tags": "x"}, files={"other": ("x.txt", b"x")})
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"
    files = [("files[]", (f"f{i}.pdf", pdf(f"doc {i} {uuid.uuid4()}"), "application/pdf")) for i in range(21)]
    r = await client.post("/documents", headers=org.h, files=files)
    assert r.status_code == 422
    r = await client.post("/documents", headers=org.h, json={"files": []})
    assert r.status_code == 422


async def test_upload_too_large(client, monkeypatch):
    from app.core.config import get_settings

    org = await register(client)
    monkeypatch.setattr(get_settings(), "max_upload_mb", 1)
    big = pdf("x" * (1024 * 1024 + 10))
    res = await upload(org, [("big.pdf", big)])
    assert res["items"][0]["status"] == "rejected" and res["items"][0]["error"] == "PAYLOAD_TOO_LARGE"


async def test_idempotency_key(client):
    org = await register(client)
    files = [("files[]", ("i.pdf", pdf(f"idem {uuid.uuid4()}"), "application/pdf"))]
    h = {**org.h, "Idempotency-Key": "k-1"}
    r1 = await client.post("/documents", headers=h, files=files)
    r2 = await client.post("/documents", headers=h, files=files)
    assert r1.json() == r2.json() and r1.json()["items"][0]["status"] == "queued"


async def test_list_filters_sort_pagination_patch_delete(client):
    org = await register(client)
    await upload(org, [(f"doc{i}.pdf", pdf(invoice_text(f"INV-L{i}") + f"\nunique {uuid.uuid4()}")) for i in range(3)],
                 tags="batch1")
    await upload(org, [("letter.pdf", pdf(f"Dear sir, unclear content {uuid.uuid4()}"))])
    await drain_jobs()
    r = await client.get("/documents", headers=org.h)
    body = r.json()
    assert body["total"] == 4 and body["next_cursor"] is None
    assert {"id", "filename", "mime_type", "page_count", "status", "doc_type", "classification_confidence",
            "risk_score", "risk_level", "open_findings", "tags", "uploaded_by", "created_at",
            "processed_at"} <= set(body["items"][0])
    assert body["items"][0]["uploaded_by"]["full_name"] == "Ada Admin"
    r = await client.get("/documents", params={"doc_type": "invoice"}, headers=org.h)
    assert r.json()["total"] == 3
    r = await client.get("/documents", params={"tag": "batch1", "limit": 2, "sort": "filename:asc"}, headers=org.h)
    p1 = r.json()
    assert p1["total"] == 3 and [d["filename"] for d in p1["items"]] == ["doc0.pdf", "doc1.pdf"]
    p2 = (await client.get("/documents", params={"tag": "batch1", "limit": 2, "sort": "filename:asc",
                                                 "cursor": p1["next_cursor"]}, headers=org.h)).json()
    assert [d["filename"] for d in p2["items"]] == ["doc2.pdf"] and p2["next_cursor"] is None
    r = await client.get("/documents", params={"q": "INV-L1"}, headers=org.h)
    assert r.json()["total"] == 1
    r = await client.get("/documents", params={"status": "needs_review"}, headers=org.h)
    assert r.json()["total"] == 1 and r.json()["items"][0]["filename"] == "letter.pdf"
    r = await client.get("/documents", params={"sort": "bogus:desc"}, headers=org.h)
    assert r.status_code == 422
    r = await client.get("/documents", params={"cursor": "not-a-cursor"}, headers=org.h)
    assert r.status_code == 422
    doc_id = p1["items"][0]["id"]
    r = await client.patch(f"/documents/{doc_id}", json={"tags": ["a", "b"], "filename": "renamed.pdf"},
                           headers=org.h)
    assert r.status_code == 200 and r.json()["filename"] == "renamed.pdf" and r.json()["tags"] == ["a", "b"]
    assert r.status_code == 200 and r.json()["sha256"] and r.json()["size_bytes"] > 0
    r = await client.delete(f"/documents/{doc_id}", headers=org.h)
    assert r.status_code == 204
    assert (await client.get(f"/documents/{doc_id}", headers=org.h)).status_code == 404
    assert (await client.get("/documents", headers=org.h)).json()["total"] == 3


async def test_file_pages_and_image_with_query_token(client):
    org = await register(client)
    content = pdf("INVOICE page one\fpage two text " + uuid.uuid4().hex)
    res = await upload(org, [("two.pdf", content)])
    doc_id = res["items"][0]["document_id"]
    await drain_jobs()
    r = await client.get(f"/documents/{doc_id}/file", headers=org.h)
    assert r.status_code == 200 and r.content == content
    assert "two.pdf" in r.headers["content-disposition"]
    pages = (await client.get(f"/documents/{doc_id}/pages", headers=org.h)).json()
    assert [p["page_number"] for p in pages] == [1, 2]
    assert pages[0]["has_text_layer"] is True and pages[0]["ocr_confidence"] == 0.95
    tok = org.tokens["access_token"]
    r = await client.get(f"/documents/{doc_id}/pages/1/image", params={"access_token": tok})
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content.startswith(b"\x89PNG")
    r = await client.get(f"/documents/{doc_id}/pages/1/image", params={"access_token": tok, "width": 20})
    from PIL import Image

    assert Image.open(io.BytesIO(r.content)).width == 20
    r = await client.get(f"/documents/{doc_id}/file", params={"access_token": tok})
    assert r.status_code == 200
    r = await client.get(f"/documents/{doc_id}/pages/9/image", headers=org.h)
    assert r.status_code == 404
    text = (await client.get(f"/documents/{doc_id}/text", headers=org.h)).json()
    assert text["pages"][1]["text"].startswith("page two")
    ocr = (await client.get(f"/documents/{doc_id}/pages/1/ocr", headers=org.h)).json()
    assert ocr["engine"] == "native" and ocr["blocks"][0]["lines"][0]["text"] == "INVOICE page one"
    # query token is not accepted on non-GET requests
    r = await client.delete(f"/documents/{doc_id}", params={"access_token": tok})
    assert r.status_code == 401


async def test_reprocess_partial_stages(client):
    org = await register(client)
    res = await upload(org, [("r.pdf", pdf(invoice_text("INV-R1") + uuid.uuid4().hex))])
    doc_id = res["items"][0]["document_id"]
    await drain_jobs()
    r = await client.post(f"/documents/{doc_id}/reprocess", json={"stages": ["summarize", "risk"]}, headers=org.h)
    assert r.status_code == 202
    job = r.json()
    assert [s["stage"] for s in job["stages"]] == ["risk", "summarize"] and job["status"] == "queued"
    r = await client.post(f"/documents/{doc_id}/reprocess", json={"stages": ["nope"]}, headers=org.h)
    assert r.status_code == 422
    await drain_jobs()
    job = (await client.get(f"/jobs/{job['id']}", headers=org.h)).json()
    assert job["status"] == "succeeded"
    assert all(s["status"] == "succeeded" for s in job["stages"])
    assert all("duration_ms" in s["metrics"] for s in job["stages"])
