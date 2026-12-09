from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from typing import Any

import pytest

from intellidoc_ml.contracts import DocumentText, RetrievedChunk, RiskContext
from intellidoc_ml.genai import prompts
from intellidoc_ml.genai.providers import register_provider, resolve_name
from intellidoc_ml.genai.providers.base import ProviderError, is_retryable, with_retries
from intellidoc_ml.genai.providers.fake import FakeProvider
from intellidoc_ml.genai.rag import MarkerStreamFilter, finalize_citations
from intellidoc_ml.genai.redaction import PLACEHOLDER_RE, Redactor, StreamRehydrator, unredact


@pytest.fixture(scope="module")
def contract_chunks(svc: Any, docs: dict[str, DocumentText]) -> list[RetrievedChunk]:
    chunks = svc.chunk(docs["04_contract_auto_renewal.pdf"])
    return [
        RetrievedChunk(f"c{i}", "doc-4", "04_contract_auto_renewal.pdf", c.page_number, c.text, c.bbox, 0.5)
        for i, c in enumerate(chunks)
    ]


@pytest.fixture()
def fake() -> Iterator[FakeProvider]:
    p = FakeProvider()
    register_provider("fake", p)
    yield p


def test_no_keys_means_extractive() -> None:
    assert resolve_name(None) == "extractive"
    assert resolve_name("gemini") == "extractive"
    assert resolve_name("openai") == "extractive"


def test_extractive_answer_is_grounded(svc: Any, contract_chunks: list[RetrievedChunk]) -> None:
    a = svc.answer("Does the agreement renew automatically?", contract_chunks)
    assert a.provider == "extractive" and a.citations
    assert "automatically renew" in a.content and "[1]" in a.content
    source = " ".join(" ".join(c.text.split()) for c in a.citations)
    for sentence in a.content.split(" [")[0:1]:
        assert sentence.strip(". ")[:40] in source  # copied from the cited text
    law = svc.answer("Which jurisdiction's law governs this contract?", contract_chunks)
    assert "New York" in law.content


def test_extractive_not_found(svc: Any, contract_chunks: list[RetrievedChunk]) -> None:
    a = svc.answer("What is the capital of Mongolia?", contract_chunks)
    assert a.citations == () and "could not find" in a.content


def test_extractive_stream_matches_chunks(svc: Any, contract_chunks: list[RetrievedChunk]) -> None:
    text = "".join(svc.answer_stream("Is there an exclusivity obligation?", contract_chunks))
    assert "exclusively" in text
    final, cited = finalize_citations(text, contract_chunks)
    assert cited and "[1]" in final


def test_fake_provider_strips_invalid_markers(
    svc: Any, contract_chunks: list[RetrievedChunk], fake: FakeProvider
) -> None:
    a = svc.answer("What is this?", contract_chunks[:2], provider="fake")
    assert a.provider == "fake" and "[99]" not in a.content and "[1]" in a.content
    assert len(a.citations) == 1
    system, user = fake.calls[-1][0].content, fake.calls[-1][1].content
    assert "ONLY from the numbered context" in system and "<<<" in user
    streamed = "".join(svc.answer_stream("What is this?", contract_chunks[:2], provider="fake"))
    assert "[99]" not in streamed and "[1]" in streamed


def test_marker_stream_filter() -> None:
    f = MarkerStreamFilter(2)
    out = "".join(f.feed(p) for p in ["A [", "1", "] b [3", "] c [2][", "x]"]) + f.flush()
    assert out == "A [1] b  c [2][x]"


def test_finalize_renumbers() -> None:
    chunks = [RetrievedChunk(str(i), "d", "f", 1, "t", None, 0.0) for i in range(3)]
    content, cited = finalize_citations("X [3]. Y [1][7]. Z [3].", chunks)
    assert content == "X [1]. Y [2]. Z [1]." and [c.chunk_id for c in cited] == ["2", "0"]


def test_redaction_and_rehydration(svc: Any, docs: dict[str, DocumentText]) -> None:
    text = docs["01_invoice_clean.pdf"].pages[0].text
    ents = svc.extract_entities(docs["01_invoice_clean.pdf"])
    red = svc.redact(text, ents)
    assert "GB82 WEST 1234 5698 7654 32" not in red and PLACEHOLDER_RE.search(red)
    assert "billing@northwind-supplies.co.uk" not in red
    assert unredact(red) == text  # facade placeholders are reversible in-process
    r = Redactor()
    out = r.redact("Mail a.b@x.example, IBAN GB82 WEST 1234 5698 7654 32")
    assert out == "Mail [EMAIL_1], IBAN [IBAN_1]"
    assert r.rehydrate(out) == "Mail a.b@x.example, IBAN GB82 WEST 1234 5698 7654 32"
    assert r.rehydrate("unknown [EMAIL_9999] but [NOTE_1] stays") == "unknown [redacted] but [NOTE_1] stays"


def _doc(*lines: str) -> DocumentText:
    from intellidoc_ml.contracts import OCRBlock, OCRLine, PageOCR

    ocr = [OCRLine(t, (0.1, 0.1 + i * 0.03, 0.9, 0.12 + i * 0.03), 1.0) for i, t in enumerate(lines)]
    return DocumentText(
        (PageOCR(1, "\n".join(lines), (OCRBlock("text", (0.1, 0.1, 0.9, 0.5), tuple(ocr)),), 1.0, "native"),)
    )


PII_DOC = (
    "Harborview Property Management, Seattle office",
    "Please contact our resident services team at frontdesk@harborview.example or call (206) 555-0110 today.",
    "Your lease renewal questions can go to frontdesk@harborview.example or (206) 555-0110 before February 1.",
    "Elevator maintenance requests are handled by frontdesk@harborview.example and (206) 555-0110 as well.",
)


def _no_placeholders(s: str) -> None:
    assert not PLACEHOLDER_RE.search(s), s
    assert "[EMAIL_" not in s and "[PHONE_" not in s


def test_extractive_outputs_have_no_placeholders(svc: Any, docs: dict[str, DocumentText]) -> None:
    raw = _doc(*PII_DOC)
    s = svc.summarize(raw, {}, None)
    assert s.provider == "extractive" and "frontdesk@harborview.example" in s.content
    _no_placeholders(s.content)
    # caller pre-redacted the document with svc.redact (as the backend does when redact_pii is on)
    ents = svc.extract_entities(raw)
    pre = DocumentText(tuple(dataclasses.replace(p, text=svc.redact(p.text, ents)) for p in raw.pages))
    assert "[EMAIL_" in pre.pages[0].text
    s2 = svc.summarize(pre, {}, None)
    _no_placeholders(s2.content)
    assert "frontdesk@harborview.example" in s2.content and "(206) 555-0110" in s2.content
    for kp in s2.key_points:
        _no_placeholders(kp)
    # real sample: 01 invoice header has an email + phone
    inv = docs["01_invoice_clean.pdf"]
    inv_pre = DocumentText(
        tuple(dataclasses.replace(p, text=svc.redact(p.text, svc.extract_entities(inv))) for p in inv.pages)
    )
    _no_placeholders(svc.summarize(inv_pre, {}, None).content)
    chunk = RetrievedChunk("c1", "d", "f.pdf", 1, svc.redact(PII_DOC[1], ents), None, 0.9)
    a = svc.answer("How can I contact resident services?", [chunk])
    _no_placeholders(a.content)
    assert "frontdesk@harborview.example" in a.content
    assert all(not PLACEHOLDER_RE.search(c.text) for c in a.citations)
    _no_placeholders("".join(svc.answer_stream("How can I contact resident services?", [chunk])))
    expl = svc.explain_finding(
        {
            "title": "PII",
            "severity": "medium",
            "category": "pii",
            "explanation": "Contains " + svc.redact("a.b@x.example", []),
            "evidence": [{"text": "[EMAIL_424242]", "page_number": 1}],
        }
    )
    _no_placeholders(expl)
    assert "a.b@x.example" in expl and "[redacted]" in expl


def test_external_provider_gets_redacted_text_and_output_is_rehydrated(svc: Any, fake: FakeProvider) -> None:
    raw = _doc(*PII_DOC)
    s = svc.summarize(raw, {}, None, provider="fake")
    sent = fake.calls[-1][1].content
    assert "frontdesk@harborview.example" not in sent and "555-0110" not in sent and "[EMAIL_" in sent
    assert s.provider == "fake" and "frontdesk@harborview.example" in s.content
    _no_placeholders(s.content)

    chunk = RetrievedChunk("c1", "d", "f.pdf", 1, PII_DOC[1], None, 0.9)
    a = svc.answer("How do I contact them?", [chunk], provider="fake")
    sent = fake.calls[-1][1].content
    assert "frontdesk@harborview.example" not in sent and "[EMAIL_" in sent
    assert "frontdesk@harborview.example" in a.content
    _no_placeholders(a.content)

    # FakeProvider streams in 3-char pieces, so placeholders are split across token boundaries
    pieces = list(svc.answer_stream("How do I contact them?", [chunk], provider="fake"))
    sent = fake.calls[-1][1].content
    assert "frontdesk@harborview.example" not in sent
    assert any(p.count("[") != p.count("]") or "[EMA" in p for p in fake_stream_pieces(fake))
    joined = "".join(pieces)
    assert "frontdesk@harborview.example" in joined and "[99]" not in joined
    _no_placeholders(joined)


def fake_stream_pieces(fake: FakeProvider) -> list[str]:
    return list(fake.stream(fake.calls[-1]))


def test_stream_rehydrator_split_tokens() -> None:
    r = Redactor()
    ph = r.redact("mail a.b@x.example now")  # -> "mail [EMAIL_1] now"
    assert ph == "mail [EMAIL_1] now"
    hyd = StreamRehydrator(r)
    pieces = ["mail [", "EMA", "IL_", "1] ok [1] [x] [PH", "ONE_77]", " end ["]
    out = "".join(hyd.feed(p) for p in pieces) + hyd.flush()
    assert out == "mail a.b@x.example ok [1] [x] [redacted] end ["


def test_extractive_summary(svc: Any, docs: dict[str, DocumentText], empty_history: Any) -> None:
    doc = docs["04_contract_auto_renewal.pdf"]
    ents = svc.extract_entities(doc)
    fields = {f.key: f for f in svc.extract_fields("contract", doc, ents)}
    risk = svc.assess_risk(
        RiskContext("contract", doc, fields, tuple(ents), empty_history, {"today": "2026-12-08"}),
        svc.default_risk_rules(),
    )
    s = svc.summarize(doc, fields, risk)
    assert s.provider == "extractive" and s.prompt_version == "extractive_summary_v1"
    assert "Brightline Data Services LLC" in s.content
    full = " ".join(doc.full_text().split())
    body = s.content.split("). ", 1)[1]
    assert body.split(". ")[0][:50] in full  # extracted, not generated
    assert any(p.startswith("Risk level:") for p in s.key_points)


def test_fake_summary_and_explain(svc: Any, docs: dict[str, DocumentText], fake: FakeProvider) -> None:
    doc = docs["06_receipt.pdf"]
    s = svc.summarize(doc, {}, None, provider="fake")
    assert s.provider == "fake" and s.prompt_version == "summary_v1" and s.content.startswith("Summary:")
    finding = {
        "code": "INV_TOTAL_MISMATCH",
        "title": "Invoice total does not add up",
        "severity": "high",
        "category": "financial",
        "explanation": "Subtotal + tax != total",
        "evidence": [{"text": "invoice_total: 5,000.00", "page_number": 1}],
    }
    assert svc.explain_finding(finding, provider="fake")
    base = svc.explain_finding(finding)
    assert "high severity" in base and "page 1" in base and "Check the figures" in base


def test_prompts_render_versioned() -> None:
    s, u = prompts.render(
        "rag_answer_v1",
        chunks=[{"filename": "a.pdf", "page_number": 2, "text": "hello"}],
        history=[("user", "hi")],
        question="q?",
    )
    assert "[1] a.pdf p.2" in u and "Question: q?" in u and "cite" in s


def test_retry_policy() -> None:
    class E429(Exception):
        status_code = 429

    class E401(Exception):
        status_code = 401

    calls = {"n": 0}

    def flaky() -> str:
        calls["n"] += 1
        if calls["n"] < 2:
            raise E429()
        return "ok"

    assert is_retryable(E429()) and not is_retryable(E401())
    assert with_retries(flaky, attempts=3, base_delay=0.01) == "ok"
    with pytest.raises(ProviderError):
        with_retries(lambda: (_ for _ in ()).throw(E401()), attempts=3, base_delay=0.01)
