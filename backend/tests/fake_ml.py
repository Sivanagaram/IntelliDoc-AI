"""Deterministic FakeMLService implementing intellidoc_ml.contracts.MLService for backend tests."""
from __future__ import annotations

import hashlib
import io
import re
import threading
from collections.abc import Iterator, Sequence
from typing import Any

import numpy as np
from intellidoc_ml.contracts import (
    AnswerResult,
    Chunk,
    ClassificationResult,
    DocumentText,
    EntityResult,
    FieldResult,
    FieldSchema,
    Finding,
    OCRBlock,
    OCRLine,
    PageImage,
    PageOCR,
    RetrievedChunk,
    RiskContext,
    RiskResult,
    SummaryResult,
)

DIM = 64
SCHEMAS = {
    "invoice": [FieldSchema("vendor_name", "Vendor", "string", True),
                FieldSchema("invoice_number", "Invoice number", "string", True),
                FieldSchema("invoice_date", "Invoice date", "date", False),
                FieldSchema("invoice_total", "Total", "money", True),
                FieldSchema("iban", "IBAN", "string", False)],
    "contract": [FieldSchema("party_a", "Party A", "string", True)],
}
FIELD_PATTERNS = {
    "vendor_name": (r"Vendor:\s*(.+)", "string"),
    "invoice_number": (r"Invoice Number:\s*(\S+)", "string"),
    "invoice_date": (r"Invoice Date:\s*(\d{4}-\d{2}-\d{2})", "date"),
    "invoice_total": (r"Total:\s*([\d.,]+)", "money"),
    "iban": (r"IBAN:\s*([A-Z]{2}\d{2}[A-Z0-9]{8,30})", "string"),
    "party_a": (r"Party A:\s*(.+)", "string"),
}
DEFAULT_RULES = [
    {"code": "INV_DUP_NUMBER", "name": "Duplicate invoice number", "category": "fraud", "applies_to": ["invoice"],
     "severity": "high", "weight": 1.0, "definition": {"all": [{"field": "invoice_number", "op": "exists"}]}},
    {"code": "INV_BANK_CHANGED", "name": "Vendor bank account changed", "category": "fraud",
     "applies_to": ["invoice"], "severity": "high", "weight": 1.0,
     "definition": {"all": [{"field": "iban", "op": "exists"}]}},
    {"code": "INV_DUP_CONTENT", "name": "Near-duplicate invoice", "category": "fraud", "applies_to": ["invoice"],
     "severity": "high", "weight": 1.0, "definition": {"all": [{"field": "invoice_total", "op": "exists"}]}},
    {"code": "PII_EXPOSURE", "name": "PII present", "category": "pii", "applies_to": [], "severity": "medium",
     "weight": 1.0, "definition": {"any": [{"field": "iban", "op": "exists"}]}},
    {"code": "FRAUD_MARKER", "name": "Explicit fraud marker", "category": "fraud", "applies_to": [],
     "severity": "critical", "weight": 1.0, "definition": {"all": [{"field": "text", "op": "contains_any",
                                                                     "value": ["CRITICAL-FRAUD"]}]}},
]


def _png(w: int = 40, h: int = 50) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (w, h), (255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


def _vec(text: str) -> np.ndarray:
    v = np.zeros(DIM, dtype=np.float32)
    for w in re.findall(r"\w+", text.lower()):
        h = int(hashlib.md5(w.encode()).hexdigest(), 16)
        v[h % DIM] += 1.0
    n = np.linalg.norm(v)
    return v / n if n > 0 else v


class FakeMLService:
    embedding_model = "fake-hash-64"
    embedding_dim = DIM

    def __init__(self) -> None:
        self.indexes: dict[str, dict[int, np.ndarray]] = {}
        self.lock = threading.Lock()
        self.history_log: list[dict[str, Any]] = []
        self.fail_stage: str | None = None
        self.provider_name = "extractive"
        self.genai_calls: list[dict[str, Any]] = []
        self.reloads: list[tuple[str, str]] = []

    # preprocessing / OCR
    def preprocess(self, data: bytes, mime_type: str) -> list[PageImage]:
        if self.fail_stage == "preprocess":
            raise RuntimeError("boom")
        if mime_type == "application/pdf":
            body = data.split(b"\n", 1)[1].decode("utf-8", "ignore") if b"\n" in data else ""
            pages = body.split("\f") or [""]
        else:
            pages = [""]
        png = _png()
        return [PageImage(page_number=i, width_px=40, height_px=50, dpi=72, png_bytes=png, native_text=t or None)
                for i, t in enumerate(pages, start=1)]

    def ocr_page(self, page: PageImage) -> PageOCR:
        text = page.native_text or ""
        lines = tuple(OCRLine(text=ln, bbox=(0.1, 0.05 * i, 0.9, 0.05 * i + 0.04), confidence=0.95)
                      for i, ln in enumerate(text.splitlines()) if ln.strip())
        blocks = (OCRBlock(type="text", bbox=(0.1, 0.0, 0.9, 1.0), lines=lines),) if lines else ()
        return PageOCR(page_number=page.page_number, text=text, blocks=blocks, confidence=0.95 if text else 0.3,
                       engine="native" if text else "fake-ocr", language="en" if text else None)

    # classification / NLP
    def classify(self, text: DocumentText) -> ClassificationResult:
        t = text.full_text().lower()
        if "invoice" in t:
            dt, conf = "invoice", 0.93
        elif "agreement" in t:
            dt, conf = "contract", 0.88
        else:
            dt, conf = "other", 0.40
        probs = {d: 0.0 for d in ("invoice", "contract", "other")}
        probs[dt] = conf
        return ClassificationResult(doc_type=dt, confidence=conf, probabilities=probs, model_name="fake-classifier",
                                    model_version="1.0.0")

    def extract_entities(self, text: DocumentText) -> list[EntityResult]:
        if self.fail_stage == "extract":
            raise RuntimeError("extract exploded")
        out = []
        for p in text.pages:
            for m in re.finditer(r"\b[A-Z]{2}\d{2}[A-Z0-9]{8,30}\b", p.text):
                out.append(EntityResult("IBAN", m.group(), m.group().upper(), p.page_number, m.start(), m.end(),
                                        (0.1, 0.1, 0.5, 0.15), 0.99, True, "rule"))
            for m in re.finditer(r"[\w.+-]+@[\w-]+\.[\w.]+", p.text):
                out.append(EntityResult("EMAIL", m.group(), m.group().lower(), p.page_number, m.start(), m.end(),
                                        None, 0.97, True, "rule"))
        return out

    def field_schemas(self) -> dict[str, list[FieldSchema]]:
        return SCHEMAS

    def extract_fields(self, doc_type: str, text: DocumentText, entities: Sequence[EntityResult]) -> list[FieldResult]:
        out = []
        keys = [fs.key for fs in SCHEMAS.get(doc_type, [])]
        for p in text.pages:
            for key in keys:
                pat, vtype = FIELD_PATTERNS[key]
                m = re.search(pat, p.text)
                if m and not any(f.key == key for f in out):
                    raw = m.group(1).strip()
                    val: Any = float(raw.replace(",", "")) if vtype == "money" else raw
                    conf = 0.5 if "LOWCONF" in p.text and key == "vendor_name" else 0.9
                    out.append(FieldResult(key, val, vtype, p.page_number, (0.1, 0.2, 0.6, 0.25), conf))
        return out

    # embeddings / vector store
    def chunk(self, text: DocumentText) -> list[Chunk]:
        out = []
        for p in text.pages:
            if p.text.strip():
                out.append(Chunk(index=len(out), page_number=p.page_number, text=p.text.strip(),
                                 token_count=len(p.text.split()), bbox=(0.0, 0.0, 1.0, 1.0)))
        return out

    def embed(self, texts: Sequence[str]) -> Any:
        return np.stack([_vec(t) for t in texts]).astype(np.float32) if texts else np.zeros((0, DIM), np.float32)

    def index_add(self, org_id: str, ids: Sequence[int], vectors: Any) -> None:
        with self.lock:
            idx = self.indexes.setdefault(org_id, {})
            for i, v in zip(ids, np.asarray(vectors), strict=True):
                idx[int(i)] = np.asarray(v, dtype=np.float32)

    def index_remove(self, org_id: str, ids: Sequence[int]) -> None:
        with self.lock:
            idx = self.indexes.setdefault(org_id, {})
            for i in ids:
                idx.pop(int(i), None)

    def index_search(self, org_id: str, query_vector: Any, k: int,
                     allow_ids: set[int] | None = None) -> list[tuple[int, float]]:
        q = np.asarray(query_vector, dtype=np.float32).reshape(-1)
        with self.lock:
            items = list(self.indexes.get(org_id, {}).items())
        scored = [(i, float(np.dot(q, v))) for i, v in items if allow_ids is None or i in allow_ids]
        scored.sort(key=lambda x: -x[1])
        return scored[:k]

    # risk
    def default_risk_rules(self) -> list[dict[str, Any]]:
        return [dict(r) for r in DEFAULT_RULES]

    def validate_rule(self, definition: dict[str, Any]) -> list[str]:
        if not any(k in definition for k in ("all", "any", "not", "field", "expr")):
            return ["definition must contain one of: all, any, not, field, expr"]
        return []

    def assess_risk(self, ctx: RiskContext, rules: Sequence[dict[str, Any]]) -> RiskResult:
        codes = {r["code"] for r in rules}
        findings: list[Finding] = []
        h = ctx.history
        log: dict[str, Any] = {"doc_type": ctx.doc_type}
        inv = ctx.fields.get("invoice_number")
        vendor = ctx.fields.get("vendor_name")
        iban = ctx.fields.get("iban")
        if "INV_DUP_NUMBER" in codes and inv:
            occ = h.field_occurrences("invoice_number", inv.value)
            log["dup_number"] = occ
            if occ:
                findings.append(Finding("INV_DUP_NUMBER", "Duplicate invoice number", "fraud", "high", "rule", 40.0,
                                        ({"text": str(inv.value), "page_number": inv.page_number, "bbox": None,
                                          "field_key": "invoice_number", "related_document_id": occ[0]},),
                                        f"Invoice number {inv.value} already seen"))
        if vendor:
            log["amount_stats"] = h.vendor_amount_stats(str(vendor.value))
            accounts = h.vendor_bank_accounts(str(vendor.value))
            log["bank_accounts"] = sorted(accounts)
            if "INV_BANK_CHANGED" in codes and iban and accounts and str(iban.value).upper() not in accounts:
                findings.append(Finding("INV_BANK_CHANGED", "Vendor bank account changed", "fraud", "high", "rule",
                                        35.0, ({"text": str(iban.value), "page_number": iban.page_number,
                                                "bbox": None, "field_key": "iban"},), "IBAN differs from history"))
        hist = h.numeric_history(ctx.doc_type)
        log["numeric_history"] = len(hist)
        log["numeric_history_rows"] = hist
        dups = h.near_duplicates(0.97)
        log["near_duplicates"] = dups
        if "INV_DUP_CONTENT" in codes and dups:
            findings.append(Finding("INV_DUP_CONTENT", "Near-duplicate invoice", "fraud", "high", "rule", 30.0,
                                    ({"text": "near duplicate", "page_number": 1, "bbox": None,
                                      "related_document_id": dups[0][0]},), f"cosine {dups[0][1]:.3f}"))
        pii = [e for e in ctx.entities if e.is_pii]
        if "PII_EXPOSURE" in codes and pii:
            findings.append(Finding("PII_EXPOSURE", "PII present", "pii", "medium", "rule", 15.0,
                                    tuple({"text": e.text, "page_number": e.page_number, "bbox": None}
                                          for e in pii[:3]),
                                    f"{len(pii)} PII entities"))
        if "FRAUD_MARKER" in codes and "CRITICAL-FRAUD" in ctx.text.full_text():
            findings.append(Finding("FRAUD_MARKER", "Explicit fraud marker", "fraud", "critical", "rule", 90.0,
                                    ({"text": "CRITICAL-FRAUD", "page_number": 1, "bbox": None},), "marker"))
        self.history_log.append(log)
        score = min(100.0, sum(f.score for f in findings))
        if any(f.severity == "critical" for f in findings):
            score = max(score, 85.0)
        level = "low" if score < 30 else "medium" if score < 60 else "high" if score < 85 else "critical"
        return RiskResult(score=score, level=level,
                          component_scores={"rules": score, "anomaly": 0.0, "text_model": 0.0},
                          findings=tuple(findings), model_versions={"rules": "fake-1"})

    def risk_features(self, ctx: RiskContext) -> dict[str, float] | None:
        """Mirrors the real (non-Protocol) helper: the anomaly feature row persisted by the backend."""
        import math

        total = ctx.fields.get("invoice_total")
        if total is None or total.value is None:
            return None
        amount = float(total.value)
        vendor = ctx.fields.get("vendor_name")
        stats = ctx.history.vendor_amount_stats(str(vendor.value)) if vendor else None
        z = 0.0
        if stats and stats.get("std"):
            z = (amount - stats["mean"]) / stats["std"]
        return {"log_amount": math.log1p(amount), "vendor_z": z, "is_weekend": 0.0, "nan_dropped": float("nan")}

    # generative AI
    # ---- generative AI (contract v1.1: ML owns redaction; callers pass RAW text + redact=)
    def resolve_provider(self, requested: str | None) -> str:
        return self.provider_name

    def _record(self, fn: str, redact: bool | None, payload: str) -> None:
        self.genai_calls.append({"fn": fn, "redact": redact, "text": payload})

    def summarize(self, text: DocumentText, fields: dict[str, FieldResult], risk: RiskResult | None,
                  provider: str | None = None, redact: bool | None = None) -> SummaryResult:
        self._record("summarize", redact, text.full_text())
        if self.fail_stage == "summarize":
            raise RuntimeError("llm down")
        body = " ".join(text.full_text().split())
        return SummaryResult(content=f"Summary: {body[:160]}", key_points=tuple(sorted(fields))[:5],
                             provider=self.provider_name, model="fake-extractive", prompt_version="summary_v1")

    def answer(self, question: str, chunks: Sequence[RetrievedChunk], history: Sequence[tuple[str, str]] = (),
               provider: str | None = None, redact: bool | None = None) -> AnswerResult:
        self._record("answer", redact, " | ".join(c.text for c in chunks))
        content = "Based on the documents [1]." if chunks else "Not found in the documents."
        return AnswerResult(content=content, citations=tuple(chunks), provider=self.provider_name, model="fake")

    def answer_stream(self, question: str, chunks: Sequence[RetrievedChunk], history: Sequence[tuple[str, str]] = (),
                      provider: str | None = None, redact: bool | None = None) -> Iterator[str]:
        self._record("answer_stream", redact, " | ".join(c.text for c in chunks))
        yield from (["Based ", "on ", "the ", "documents ", "[1]."] if chunks else ["Not ", "found."])

    def explain_finding(self, finding: dict[str, Any], provider: str | None = None,
                        redact: bool | None = None) -> str:
        self._record("explain_finding", redact, str(finding))
        return f"{finding.get('title')}: plain-language explanation"

    def redact(self, text: str, entities: Sequence[EntityResult]) -> str:
        out = text
        for n, e in enumerate(sorted(entities, key=lambda e: -e.char_start), start=1):
            out = out[:e.char_start] + f"[{e.label}_{n}]" + out[e.char_end:]
        return out

    def model_inventory(self) -> list[dict[str, Any]]:
        return [{"name": "fake-classifier", "task": "classifier", "version": "1.0.0", "framework": "sklearn",
                 "metrics": {"macro_f1": 0.91}, "artifact_uri": "models/fake-classifier/1.0.0/"},
                {"name": "fake-embedder", "task": "embedding", "version": "0.1.0", "framework": "numpy",
                 "metrics": {}, "artifact_uri": "models/fake-embedder/0.1.0/"}]

    def reload_model(self, name: str, version: str) -> None:
        """v1.1: raises ValueError for a version whose artefact is 'missing' (simulated by version 'broken')."""
        if version == "broken" or version.startswith("broken"):
            raise ValueError(f"artefact for {name} {version} not found")
        self.reloads.append((name, version))
