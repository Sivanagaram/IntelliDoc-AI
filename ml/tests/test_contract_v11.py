"""Contract v1.1: redact kwarg, resolve_provider, reload_model, extractive best-document selection, v2 classifier."""

from __future__ import annotations

import json
import re
import shutil
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from intellidoc_ml import model_store
from intellidoc_ml.contracts import DocumentText, OCRBlock, OCRLine, PageOCR, RetrievedChunk, RiskContext
from intellidoc_ml.genai.providers import register_provider
from intellidoc_ml.genai.providers.fake import FakeProvider
from intellidoc_ml.genai.rag import finalize_citations
from intellidoc_ml.genai.redaction import PLACEHOLDER_RE

EMAIL = "frontdesk@harborview.example"
PII_LINES = (
    "Harborview Property Management, Seattle office",
    f"Please contact our resident services team at {EMAIL} or call (206) 555-0110 today.",
    f"Your lease renewal questions can go to {EMAIL} or (206) 555-0110 before February 1.",
)


def _doc(*lines: str) -> DocumentText:
    ocr = [OCRLine(t, (0.1, 0.1 + i * 0.03, 0.9, 0.12 + i * 0.03), 1.0) for i, t in enumerate(lines)]
    block = OCRBlock("text", (0.1, 0.1, 0.9, 0.5), tuple(ocr))
    return DocumentText((PageOCR(1, "\n".join(lines), (block,), 1.0, "native"),))


def _clean(s: str) -> None:
    assert not PLACEHOLDER_RE.search(s), s


@pytest.fixture()
def fake() -> Iterator[FakeProvider]:
    p = FakeProvider()
    register_provider("fake", p)
    yield p


# ---------------------------------------------------------------------------- 1) redact kwarg
@pytest.mark.parametrize("redact", [None, True, False])
def test_redact_kwarg_controls_external_payload(svc: Any, fake: FakeProvider, redact: bool | None) -> None:
    chunk = RetrievedChunk("c1", "d", "f.pdf", 1, PII_LINES[1], None, 0.9)
    outputs = [
        svc.summarize(_doc(*PII_LINES), {}, None, provider="fake", redact=redact).content,
        svc.answer("How do I contact them?", [chunk], provider="fake", redact=redact).content,
        "".join(svc.answer_stream("How do I contact them?", [chunk], provider="fake", redact=redact)),
    ]
    for call in fake.calls[-3:]:
        sent = call[1].content
        if redact is False:
            assert EMAIL in sent and "[EMAIL_" not in sent  # org redact_pii=false: raw text is sent
        else:
            assert EMAIL not in sent and "[EMAIL_" in sent  # redacted before leaving the machine
    for out in outputs:
        assert EMAIL in out  # re-hydrated
        _clean(out)
    finding = {"title": "PII", "severity": "medium", "category": "pii", "explanation": "mail a.b@x.example",
               "evidence": [{"text": "a.b@x.example", "page_number": 1}]}  # fmt: skip
    expl = svc.explain_finding(finding, provider="fake", redact=redact)
    _clean(expl)
    assert ("a.b@x.example" in fake.calls[-1][1].content) == (redact is False)


def test_extractive_never_redacts(svc: Any) -> None:
    for redact in (None, True, False):
        s = svc.summarize(_doc(*PII_LINES), {}, None, redact=redact)
        assert s.provider == "extractive" and EMAIL in s.content
        _clean(s.content)


# ---------------------------------------------------------------------------- 2) resolve_provider
def test_resolve_provider(svc: Any, fake: FakeProvider) -> None:
    for req in (None, "gemini", "openai", "extractive"):
        assert svc.resolve_provider(req) == "extractive"  # no API keys configured
    assert svc.resolve_provider("fake") == "fake"


# ---------------------------------------------------------------------------- 3) reload_model
def _copy_version(name: str, src: str, dst: str) -> Path:
    d = model_store.model_root(name) / dst
    shutil.copytree(model_store.model_root(name) / src, d, dirs_exist_ok=True)
    return d


def test_reload_model_errors(svc: Any) -> None:
    with pytest.raises(ValueError, match="unknown model"):
        svc.reload_model("bogus-model", "1.0.0")
    for name in ("doc-classifier", "anomaly-iforest", "clause-risk"):
        with pytest.raises(ValueError, match="not found"):
            svc.reload_model(name, "0.0.0-missing")
    with pytest.raises(ValueError):
        svc.reload_model("doc-classifier", "../1.0.0")


def test_reload_anomaly_and_clause_models(svc: Any, docs: dict[str, DocumentText], empty_history: Any) -> None:
    def ctx(name: str, dt: str) -> RiskContext:
        text = docs[name]
        ents = svc.extract_entities(text)
        fields = {f.key: f for f in svc.extract_fields(dt, text, ents)}
        return RiskContext(dt, text, fields, tuple(ents), empty_history, {"today": "2026-12-08"})

    contract, invoice = ctx("04_contract_auto_renewal.pdf", "contract"), ctx("01_invoice_clean.pdf", "invoice")
    dirs = [
        _copy_version("anomaly-iforest", "1.0.0", "9.9.9-test"),
        _copy_version("clause-risk", "1.0.0", "9.9.9-test"),
    ]
    try:
        svc.reload_model("anomaly-iforest", "9.9.9-test")
        svc.reload_model("clause-risk", "9.9.9-test")
        assert svc.active_model_versions()["anomaly-iforest"] == "9.9.9-test"
        assert svc.assess_risk(contract, svc.default_risk_rules()).model_versions["text_model"] == "9.9.9-test"
        assert svc.assess_risk(invoice, svc.default_risk_rules()).model_versions["anomaly"] == "global-9.9.9-test"
    finally:
        svc.reload_model("anomaly-iforest", "1.0.0")
        svc.reload_model("clause-risk", "1.0.0")
        model_store.clear_runtime()
        for d in dirs:
            shutil.rmtree(d, ignore_errors=True)
    assert svc.assess_risk(invoice, svc.default_risk_rules()).model_versions["anomaly"] == "global-1.0.0"


def test_reload_classifier_versions_thread_safe(svc: Any, docs: dict[str, DocumentText]) -> None:
    versions = model_store.available_versions("doc-classifier")
    assert "1.0.0" in versions
    doc = docs["05_bank_statement.pdf"]
    errors: list[BaseException] = []
    seen: set[str] = set()
    stop = threading.Event()

    def worker() -> None:
        while not stop.is_set():
            try:
                r = svc.classify(doc)
                assert r.doc_type == "bank_statement"
                seen.add(r.model_version)
            except BaseException as e:  # pragma: no cover
                errors.append(e)
                return

    threads = [threading.Thread(target=worker) for _ in range(3)]
    for t in threads:
        t.start()
    try:
        for _ in range(3):
            for v in versions:
                svc.reload_model("doc-classifier", v)
                assert svc.classify(doc).model_version == v
    finally:
        stop.set()
        for t in threads:
            t.join()
        model_store.clear_runtime()
        svc.reload_model("doc-classifier", model_store.active_version("doc-classifier"))
        model_store.clear_runtime()
    assert not errors and seen <= set(versions)


def test_inventory_lists_all_classifier_versions(svc: Any) -> None:
    inv = [m for m in svc.model_inventory() if m["name"] == "doc-classifier"]
    assert {m["version"] for m in inv} == set(model_store.available_versions("doc-classifier"))
    assert sum(1 for m in inv if m["is_active"]) == 1
    assert all(m["task"] == "classifier" for m in inv)


# ---------------------------------------------------------------------------- 4) classifier v2
def test_classifier_v2_artefact_and_samples(svc: Any, docs: dict[str, DocumentText]) -> None:
    d = model_store.model_root("doc-classifier") / "2.0.0"
    if not (d / "model.pt").exists():
        pytest.skip("v2 artefact not trained (run ml/training/classification/train_torch.py)")
    m = json.loads((d / "metrics.json").read_text())
    cmp = m["comparison_vs_v1_same_split"]
    assert {"macro_f1", "ece"} <= set(cmp["v1"]) and {"macro_f1", "ece"} <= set(cmp["v2"])
    expected_default = "2.0.0" if cmp["v2_at_least_as_good_on_f1_and_ece"] else "1.0.0"
    assert m["default_active_version"] == expected_default
    assert (d.parent / "ACTIVE").read_text().strip() == expected_default
    try:
        svc.reload_model("doc-classifier", "2.0.0")
        r = svc.classify(docs["01_invoice_clean.pdf"])
        assert r.model_version == "2.0.0" and r.doc_type == "invoice"
        assert abs(sum(r.probabilities.values()) - 1) < 1e-3
    finally:
        model_store.clear_runtime()
        svc.reload_model("doc-classifier", model_store.active_version("doc-classifier"))
        model_store.clear_runtime()


# ---------------------------------------------------------------------------- 6) extractive best-document selection
@pytest.fixture(scope="module")
def invoice_chunks(svc: Any, docs: dict[str, DocumentText]) -> list[RetrievedChunk]:
    out: list[RetrievedChunk] = []
    for name in ("02_invoice_total_mismatch.pdf", "03_invoice_duplicate_number.pdf", "01_invoice_clean.pdf",
                 "07_invoice_scanned.jpg"):  # fmt: skip
        for i, c in enumerate(svc.chunk(docs[name])):
            out.append(RetrievedChunk(f"{name}:{i}", name.split("_")[0], name, c.page_number, c.text, c.bbox, 0.5))
    return out


def test_extractive_answers_from_best_document(svc: Any, invoice_chunks: list[RetrievedChunk]) -> None:
    q = "What is the total due on the invoice from the clean invoice?"
    a = svc.answer(q, invoice_chunks)
    assert a.citations and {c.document_id for c in a.citations} == {"01"}
    assert "2,180.64" in a.content and "5,000.00" not in a.content and "1,365.32" not in a.content
    b = svc.answer("What is the total on the total mismatch invoice?", invoice_chunks)
    assert {c.document_id for c in b.citations} == {"02"} and "5,000.00" in b.content
    final, cited = finalize_citations("".join(svc.answer_stream(q, invoice_chunks)), invoice_chunks)
    assert {c.document_id for c in cited} == {"01"} and "[1]" in final


def test_extractive_comparative_question_spans_documents(svc: Any, invoice_chunks: list[RetrievedChunk]) -> None:
    from intellidoc_ml.genai.extractive import is_comparative

    assert is_comparative("Compare the total due across all invoices")
    assert not is_comparative("What is the total due on the clean invoice?")
    a = svc.answer("Compare the total due across all invoices", invoice_chunks)
    assert len({c.document_id for c in a.citations}) >= 3
    markers = {int(m) for m in re.findall(r"\[(\d+)\]", a.content)}
    assert markers == set(range(1, len(a.citations) + 1))  # citations stay valid
