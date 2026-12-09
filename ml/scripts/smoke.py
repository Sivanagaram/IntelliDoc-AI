"""End-to-end smoke test of the MLService facade on every sample document.

Usage:  ml/.venv/Scripts/python ml/scripts/smoke.py [--samples ml/samples] [--keep-index]

Runs preprocess -> ocr -> classify -> entities -> fields -> chunk/embed/index/search -> risk -> summarize -> answer
for each sample, using an in-memory HistoryLookup that accumulates the previously processed documents (so the
duplicate-invoice and bank-change rules can fire), and prints a summary table. The FAISS index is written to a
temporary directory unless --keep-index is given.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import tempfile
import time
import warnings
from pathlib import Path
from typing import Any

os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
warnings.filterwarnings("ignore")
import torch  # noqa: E402,F401  (Windows: torch DLLs before paddle)

from intellidoc_ml.contracts import DocumentText, RetrievedChunk, RiskContext  # noqa: E402
from intellidoc_ml.service import get_ml_service  # noqa: E402

MIMES = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".tif": "image/tiff",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
QUESTIONS = {
    "invoice": "What is the total amount due?",
    "receipt": "How was the purchase paid?",
    "purchase_order": "When is the delivery date?",
    "bank_statement": "What is the closing balance?",
    "contract": "Does the agreement renew automatically?",
    "id_document": "When does the document expire?",
    "insurance_claim": "What caused the damage?",
    "letter": "When is the lease due for renewal?",
    "other": "What is this document about?",
}


class SmokeHistory:
    """HistoryLookup over the documents processed so far in this run."""

    def __init__(self) -> None:
        self.docs: list[dict[str, Any]] = []
        self.current: dict[str, Any] = {}

    def field_occurrences(self, key: str, value: Any) -> list[str]:
        return [d["id"] for d in self.docs if str(d["fields"].get(key, "")).casefold() == str(value).casefold()]

    def vendor_amount_stats(self, vendor: str) -> dict[str, float] | None:
        return None

    def vendor_bank_accounts(self, vendor: str) -> set[str]:
        return {
            d["fields"]["iban"]
            for d in self.docs
            if d["fields"].get("vendor_name") == vendor and d["fields"].get("iban")
        }

    def numeric_history(self, doc_type: str, limit: int = 2000) -> list[dict[str, Any]]:
        return []

    def near_duplicates(self, threshold: float = 0.97) -> list[tuple[str, float]]:
        vec = self.current.get("vec")
        if vec is None:
            return []
        out = []
        for d in self.docs:
            if d["doc_type"] == self.current.get("doc_type") and d.get("vec") is not None:
                cos = float(d["vec"] @ vec)
                if cos >= threshold:
                    out.append((d["id"], round(cos, 4)))
        return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--samples", default=str(Path(__file__).resolve().parents[1] / "samples"))
    ap.add_argument("--keep-index", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO if args.verbose else logging.ERROR)
    for noisy in ("ppocr", "paddlex", "httpx", "sentence_transformers", "transformers"):
        logging.getLogger(noisy).setLevel(logging.ERROR)

    svc = get_ml_service()
    if not args.keep_index:
        from intellidoc_ml.vector.faiss_store import FaissStore

        svc._store = FaissStore(Path(tempfile.mkdtemp(prefix="smoke-faiss-")), dim=svc.embedding_dim)
    rules = svc.default_risk_rules()
    history = SmokeHistory()
    org = "smoke-org"
    next_id = 1
    chunk_meta: dict[int, RetrievedChunk] = {}
    rows: list[list[str]] = []
    details: list[str] = []
    t_all = time.time()
    files = sorted(p for p in Path(args.samples).iterdir() if p.suffix.lower() in MIMES)
    for path in files:
        t0 = time.time()
        timings: dict[str, float] = {}

        def lap(name: str, start: float, timings: dict[str, float] = timings) -> float:
            now = time.time()
            timings[name] = now - start
            return now

        t = time.time()
        pages = svc.preprocess(path.read_bytes(), MIMES[path.suffix.lower()])
        t = lap("pre", t)
        doc = DocumentText(tuple(svc.ocr_page(p) for p in pages))
        t = lap("ocr", t)
        cls = svc.classify(doc)
        t = lap("cls", t)
        ents = svc.extract_entities(doc)
        fields = {f.key: f for f in svc.extract_fields(cls.doc_type, doc, ents)}
        t = lap("nlp", t)
        chunks = svc.chunk(doc)
        vecs = svc.embed([c.text for c in chunks])
        ids = list(range(next_id, next_id + len(chunks)))
        next_id += len(chunks)
        svc.index_add(org, ids, vecs)
        for i, c in zip(ids, chunks, strict=True):
            chunk_meta[i] = RetrievedChunk(str(i), path.stem, path.name, c.page_number, c.text, c.bbox, 0.0)
        doc_vec = vecs.mean(axis=0)
        doc_vec /= (doc_vec @ doc_vec) ** 0.5 or 1.0
        q = QUESTIONS.get(cls.doc_type, QUESTIONS["other"])
        hits = svc.index_search(org, svc.embed_query(q), k=4, allow_ids=set(ids))
        retrieved = [
            RetrievedChunk(
                chunk_meta[i].chunk_id,
                path.stem,
                path.name,
                chunk_meta[i].page_number,
                chunk_meta[i].text,
                chunk_meta[i].bbox,
                s,
            )
            for i, s in hits
        ]
        t = lap("emb", t)
        history.current = {"vec": doc_vec, "doc_type": cls.doc_type}
        risk = svc.assess_risk(
            RiskContext(cls.doc_type, doc, fields, tuple(ents), history, {"today": "2026-12-08"}), rules
        )
        t = lap("risk", t)
        summary = svc.summarize(doc, fields, risk)
        ans = svc.answer(q, retrieved)
        t = lap("genai", t)
        history.docs.append(
            {
                "id": path.stem,
                "doc_type": cls.doc_type,
                "vec": doc_vec,
                "fields": {k: f.value for k, f in fields.items() if isinstance(f.value, str | float)},
            }
        )
        schema = svc.field_schemas()[cls.doc_type]
        req = [s.key for s in schema if s.required]
        filled_req = sum(1 for k in req if fields[k].value not in (None, "", []))
        filled = sum(1 for f in fields.values() if f.value not in (None, "", []))
        rows.append(
            [
                path.name[:30],
                f"{cls.doc_type} {cls.confidence:.2f}",
                f"{doc.pages[0].engine[:15]} {doc.pages[0].confidence:.2f}",
                str(len(pages)),
                str(len(ents)),
                f"{filled}/{len(schema)} req {filled_req}/{len(req)}",
                str(len(chunks)),
                f"{risk.score:5.1f} {risk.level}",
                ",".join(f.code for f in risk.findings[:4]) or "-",
                summary.provider,
                f"{time.time() - t0:5.1f}s",
            ]
        )
        details.append(
            f"{path.name}: Q: {q}\n    A: {ans.content[:160]} (citations={len(ans.citations)})\n"
            f"    summary: {summary.content[:160]}\n    timings: "
            + " ".join(f"{k}={v:.1f}s" for k, v in timings.items())
        )
    header = [
        "file",
        "class conf",
        "ocr engine conf",
        "pg",
        "ents",
        "fields",
        "chk",
        "risk",
        "findings",
        "summary",
        "time",
    ]
    widths = [max(len(r[i]) for r in rows + [header]) for i in range(len(header))]
    line = " | ".join(h.ljust(w) for h, w in zip(header, widths, strict=True))
    print(line)
    print("-" * len(line))
    for r in rows:
        print(" | ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)))
    print()
    for d in details:
        print(d)
    print(
        f"\n{len(rows)} documents in {time.time() - t_all:.1f}s; FAISS vectors for {org}: "
        f"{svc._vector_store().count(org)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
