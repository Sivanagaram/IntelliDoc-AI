from __future__ import annotations

import uuid

import pytest
from conftest import drain_jobs, invoice_text, pdf, register, upload

# (method, path-template, min_role, json body)
RBAC_MATRIX = [
    ("GET", "/users", "admin", None),
    ("GET", "/audit-logs", "admin", None),
    ("PATCH", "/organization", "admin", {"name": "x"}),
    ("GET", "/jobs", "admin", None),
    ("GET", "/models", "admin", None),
    ("GET", "/dashboard/pipeline-health", "admin", None),
    ("POST", "/risk/rules/validate", "admin", {"definition": {"all": []}}),
    ("GET", "/risk/rules", "analyst", None),
    ("POST", "/documents/{doc}/reprocess", "analyst", {"stages": ["risk"]}),
    ("PATCH", "/documents/{doc}", "analyst", {"tags": ["t"]}),
    ("GET", "/review/queue", "reviewer", None),
    ("PATCH", "/documents/{doc}/fields/vendor_name", "reviewer", {"value": "V"}),
    ("GET", "/documents", "viewer", None),
    ("GET", "/documents/{doc}", "viewer", None),
    ("POST", "/search", "viewer", {"query": "invoice"}),
    ("GET", "/dashboard/overview", "viewer", None),
    ("GET", "/organization", "viewer", None),
]
RANK = {"viewer": 0, "reviewer": 1, "analyst": 2, "admin": 3}


@pytest.fixture(scope="module")
async def rbac_env(app):
    import httpx

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test/api/v1") as c:
        org = await register(c)
        res = await upload(org, [("rbac.pdf", pdf(invoice_text("INV-RBAC") + uuid.uuid4().hex))])
        await drain_jobs()
        headers = {"admin": org.h}
        for role in ("analyst", "reviewer", "viewer"):
            headers[role] = await org.add_user(role)
        yield headers, res["items"][0]["document_id"]


@pytest.mark.parametrize("method,path,min_role,body", RBAC_MATRIX)
async def test_rbac_matrix(client, rbac_env, method, path, min_role, body):
    headers, doc = rbac_env
    for role, h in headers.items():
        r = await client.request(method, path.format(doc=doc), headers=h, json=body)
        allowed = RANK[role] >= RANK[min_role]
        if allowed:
            assert r.status_code < 400, (role, method, path, r.status_code, r.text)
        else:
            assert r.status_code == 403, (role, method, path, r.status_code)
            assert r.json()["error"]["code"] == "FORBIDDEN"


async def test_tenant_isolation(client):
    a = await register(client, "Org A")
    b = await register(client, "Org B")
    await drain_jobs()
    res = await upload(a, [("secret.pdf", pdf(invoice_text("INV-SECRET", vendor="Zorblax Holdings") + " zorblax"))])
    doc, job = res["items"][0]["document_id"], res["items"][0]["job_id"]
    await drain_jobs()
    r = await client.post("/chat/sessions", json={}, headers=a.h)
    sid = r.json()["id"]
    msg = (await client.post(f"/chat/sessions/{sid}/messages", json={"content": "zorblax"}, headers=a.h)).json()
    finding = (await client.get("/risk/findings", headers=a.h)).json()["items"][0]

    # org A sees its data
    assert (await client.get(f"/documents/{doc}", headers=a.h)).status_code == 200
    assert (await client.post("/search", json={"query": "zorblax"}, headers=a.h)).json()["results"]

    # org B sees none of it
    for path in (f"/documents/{doc}", f"/documents/{doc}/file", f"/documents/{doc}/pages",
                 f"/documents/{doc}/pages/1/image", f"/documents/{doc}/risk", f"/documents/{doc}/fields",
                 f"/documents/{doc}/entities", f"/documents/{doc}/classification", f"/documents/{doc}/summary",
                 f"/documents/{doc}/similar", f"/documents/{doc}/text", f"/jobs/{job}", f"/jobs/{job}/events",
                 f"/chat/sessions/{sid}"):
        r = await client.get(path, headers=b.h)
        assert r.status_code == 404, (path, r.status_code)
    assert (await client.get("/documents", headers=b.h)).json()["total"] == 0
    assert (await client.get("/risk/findings", headers=b.h)).json()["total"] == 0
    assert (await client.get("/chat/sessions", headers=b.h)).json()["total"] == 0
    assert (await client.post("/search", json={"query": "zorblax"}, headers=b.h)).json()["results"] == []
    assert (await client.post("/search", json={"query": "zorblax", "filters": {"document_ids": [doc]}},
                              headers=b.h)).json()["results"] == []
    assert (await client.patch(f"/risk/findings/{finding['id']}", json={"status": "confirmed"},
                               headers=b.h)).status_code == 404
    assert (await client.post(f"/risk/findings/{finding['id']}/explain", headers=b.h)).status_code == 404
    assert (await client.post(f"/chat/messages/{msg['id']}/feedback", json={"value": 1},
                              headers=b.h)).status_code == 404
    assert (await client.delete(f"/documents/{doc}", headers=b.h)).status_code == 404
    assert (await client.post(f"/documents/{doc}/reprocess", json={}, headers=b.h)).status_code == 404
    assert (await client.post("/chat/sessions", json={"document_ids": [doc]}, headers=b.h)).status_code == 404
    ov = (await client.get("/dashboard/overview", headers=b.h)).json()
    assert ov["documents_total"] == 0 and ov["by_type"]["invoice"] == 0
    assert (await client.get("/dashboard/top-findings", headers=b.h)).json()["items"] == []
    users_b = (await client.get("/users", headers=b.h)).json()
    assert users_b["total"] == 1
    me_a = await a.me()
    assert (await client.patch(f"/users/{me_a['id']}", json={"full_name": "pwned"}, headers=b.h)).status_code == 404
    # B's own chat cannot retrieve A's chunks
    sid_b = (await client.post("/chat/sessions", json={}, headers=b.h)).json()["id"]
    mb = (await client.post(f"/chat/sessions/{sid_b}/messages", json={"content": "zorblax"}, headers=b.h)).json()
    assert mb["citations"] == [] and "Not found" in mb["content"]
