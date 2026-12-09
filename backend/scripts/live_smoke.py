"""Live smoke test against a running API: register, upload ml/samples/*, wait, check classification/risk/search/chat.

Usage: .venv/Scripts/python scripts/live_smoke.py [--base http://127.0.0.1:8000/api/v1] [--timeout 900]
"""
from __future__ import annotations

import argparse
import json
import time
import uuid
from pathlib import Path

import httpx

REPO = Path(__file__).resolve().parents[2]
POLL_SECONDS = 3


class RetryClient(httpx.Client):
    """Retries transport errors (e.g. keep-alive races: RemoteProtocolError) 3 times with backoff."""

    def request(self, *a, **kw):  # type: ignore[no-untyped-def, override]
        for attempt in range(3):
            try:
                return super().request(*a, **kw)
            except httpx.TransportError as exc:
                if attempt == 2:
                    raise
                wait = 1.5 * (2 ** attempt)
                print(f"  [retry] {type(exc).__name__}: {exc} -> retrying in {wait:.1f}s")
                time.sleep(wait)
        raise RuntimeError("unreachable")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000/api/v1")
    ap.add_argument("--timeout", type=int, default=1200)
    args = ap.parse_args()
    c = RetryClient(base_url=args.base, timeout=120)
    email = f"live-{uuid.uuid4().hex[:8]}@example.com"
    tok = c.post("/auth/register", json={"org_name": "Live Smoke", "full_name": "Live Tester", "email": email,
                                         "password": "live-smoke-pass"}).json()
    h = {"Authorization": f"Bearer {tok['access_token']}"}
    samples = sorted(p for p in (REPO / "ml" / "samples").iterdir() if p.suffix.lower() in
                     {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".docx"})
    files = [("files[]", (p.name, p.read_bytes(), "application/octet-stream")) for p in samples]
    up = c.post("/documents", headers=h, files=files).json()
    print("UPLOAD", [(i["filename"], i["status"]) for i in up["items"]])
    t0 = time.time()
    while time.time() - t0 < args.timeout:
        docs = c.get("/documents", headers=h, params={"limit": 100}).json()["items"]
        pending = [d for d in docs if d["status"] in ("queued", "processing", "uploaded")]
        if not pending:
            break
        time.sleep(POLL_SECONDS)
    print(f"PROCESSED in {time.time() - t0:.0f}s")
    docs = c.get("/documents", headers=h, params={"limit": 100, "sort": "filename:asc"}).json()["items"]
    for d in docs:
        print(f"DOC {d['filename']:34s} status={d['status']:12s} type={d['doc_type']} "
              f"conf={d['classification_confidence']} risk={d['risk_level']}({d['risk_score']}) "
              f"open_findings={d['open_findings']}")
        if d["status"] == "failed":
            print("   ERROR", c.get(f"/documents/{d['id']}", headers=h).json().get("error_message"))
    fnd = c.get("/risk/findings", headers=h, params={"limit": 100}).json()
    print("FINDINGS", fnd["total"], sorted({(f["document"]["filename"], f["code"]) for f in fnd["items"]}))
    for q in ("invoice total amount due", "auto renewal notice period", "bank statement closing balance"):
        r = c.post("/search", headers=h, json={"query": q, "k": 3}).json()
        print("SEARCH", repr(q), r.get("took_ms"), [(x["document"]["filename"], round(x["score"], 4),
                                                    x["scores"]) for x in r.get("results", [])])
    sid = c.post("/chat/sessions", headers=h, json={}).json()["id"]
    m = c.post(f"/chat/sessions/{sid}/messages", headers=h,
               json={"content": "Which contract has an auto-renewal clause?"}).json()
    print("CHAT", json.dumps({"content": m.get("content", m)[:400] if isinstance(m.get("content"), str) else m,
                              "citations": [(x["filename"], x["page_number"]) for x in m.get("citations", [])]}))
    with c.stream("POST", f"/chat/sessions/{sid}/messages", headers=h,
                  json={"content": "What is the total of the clean invoice?", "stream": True}) as r:
        events = [ln[7:] for ln in r.iter_lines() if ln.startswith("event: ")]
    print("CHAT_STREAM events", {e: events.count(e) for e in set(events)})
    print("OVERVIEW", c.get("/dashboard/overview", headers=h).json())
    print("PIPELINE", c.get("/dashboard/pipeline-health", headers=h).json())
    print("MODELS", [(m["name"], m["version"], m["is_active"]) for m in c.get("/models", headers=h).json()])
    print("RULES", len(c.get("/risk/rules", headers=h).json()))


if __name__ == "__main__":
    main()
