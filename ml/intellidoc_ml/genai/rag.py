"""Summaries, grounded answers (with [n] citations), streaming and finding explanations.

PII policy (contract v1.1, see ``redaction.py``): ML owns redaction end to end. Callers pass RAW text plus
``redact`` (None/True -> redact PII only when the resolved provider is external, i.e. gemini/openai; False -> never
redact). The local extractive provider never redacts. Every returned string is re-hydrated, so no ``[LABEL_n]``
placeholder token ever reaches the caller. Backward compatibility: text that was still pre-redacted with
``MLService.redact`` in this process is restored first (``unredact``).
"""

from __future__ import annotations

import dataclasses
import json
import logging
import re
from collections.abc import Iterator, Sequence
from typing import Any

from intellidoc_ml.config import get_settings
from intellidoc_ml.contracts import AnswerResult, DocumentText, FieldResult, RetrievedChunk, RiskResult, SummaryResult
from intellidoc_ml.embeddings.chunker import count_tokens
from intellidoc_ml.genai import extractive, prompts
from intellidoc_ml.genai.providers import EXTRACTIVE, get_provider
from intellidoc_ml.genai.providers.base import LLMProvider, Message, ProviderError
from intellidoc_ml.genai.redaction import REGISTRY, Redactor, StreamRehydrator, rehydrate, unredact

log = logging.getLogger(__name__)


def _restore_doc(text: DocumentText) -> DocumentText:
    pages = tuple(dataclasses.replace(p, text=unredact(p.text)) if "[" in p.text else p for p in text.pages)
    return DocumentText(pages)


def _restore_chunks(chunks: Sequence[RetrievedChunk]) -> list[RetrievedChunk]:
    return [dataclasses.replace(c, text=unredact(c.text)) if "[" in c.text else c for c in chunks]


def _restore_fields(fields: dict[str, FieldResult]) -> dict[str, FieldResult]:
    return {
        k: dataclasses.replace(f, value=unredact(f.value)) if isinstance(f.value, str) and "[" in f.value else f
        for k, f in fields.items()
    }


class _PassThroughRedactor(Redactor):
    """Used when redact=False: sends raw text, still guarantees no placeholder tokens in the output."""

    def redact(self, text: str, entities: Sequence[Any] = ()) -> str:
        return text


def _external_redactor(redact: bool | None = None) -> Redactor:
    """Redactor for one external-provider request. ``redact=False`` disables redaction (org setting)."""
    if redact is False:
        return _PassThroughRedactor(registry=REGISTRY)
    return Redactor(registry=REGISTRY)


MAX_CONTEXT_TOKENS = 12000
MAP_PART_TOKENS = 8000
_MARKER = re.compile(r"\[(\d+)\]")


def _infer_doc_type(fields: dict[str, FieldResult]) -> str:
    keys = set(fields)
    for dt, k in (
        ("invoice", "invoice_total"),
        ("receipt", "merchant_name"),
        ("purchase_order", "po_number"),
        ("bank_statement", "closing_balance"),
        ("contract", "governing_law"),
        ("id_document", "expiry_date"),
        ("insurance_claim", "claim_number"),
        ("letter", "recipient"),
    ):
        if k in keys:
            return dt
    return "other"


def _fmt(v: Any) -> str:
    if isinstance(v, list):
        return json.dumps(v)[:600]
    return str(v)


# ---------------------------------------------------------------------------- citations
def finalize_citations(content: str, chunks: Sequence[RetrievedChunk]) -> tuple[str, list[RetrievedChunk]]:
    """Drop markers outside 1..len(chunks); renumber the rest by first appearance."""
    order: list[int] = []

    def rep(m: re.Match[str]) -> str:
        n = int(m.group(1))
        if not 1 <= n <= len(chunks):
            return ""
        if n not in order:
            order.append(n)
        return f"[{order.index(n) + 1}]"

    cleaned = _MARKER.sub(rep, content)
    cleaned = re.sub(r"[ \t]+([.,;:!?])", r"\1", re.sub(r"[ \t]{2,}", " ", cleaned)).strip()
    return cleaned, [chunks[n - 1] for n in order]


class MarkerStreamFilter:
    """Streaming filter that holds back partial ``[nn`` markers and drops invalid ones."""

    def __init__(self, n_chunks: int) -> None:
        self.n = n_chunks
        self.buf = ""

    def feed(self, piece: str) -> str:
        self.buf += piece
        out: list[str] = []
        while self.buf:
            i = self.buf.find("[")
            if i < 0:
                out.append(self.buf)
                self.buf = ""
                break
            out.append(self.buf[:i])
            self.buf = self.buf[i:]
            m = re.match(r"\[(\d{0,4})(\])?", self.buf)
            if m is None or (not m.group(2) and len(self.buf) > len(m.group(0))):
                out.append(self.buf[0])  # not a marker
                self.buf = self.buf[1:]
                continue
            if not m.group(2):
                break  # incomplete; wait for more
            n = int(m.group(1)) if m.group(1) else 0
            if 1 <= n <= self.n:
                out.append(m.group(0))
            self.buf = self.buf[m.end() :]
        return "".join(out)

    def flush(self) -> str:
        rest, self.buf = self.buf, ""
        return "" if re.fullmatch(r"\[\d*", rest) else rest


# ---------------------------------------------------------------------------- summarise
def summarize(
    text: DocumentText,
    fields: dict[str, FieldResult],
    risk: RiskResult | None,
    provider: str | None = None,
    doc_type: str | None = None,
    redact: bool | None = None,
) -> SummaryResult:
    dt = doc_type or _infer_doc_type(fields)
    text, fields = _restore_doc(text), _restore_fields(fields)
    llm = get_provider(provider)
    if llm is not None:
        try:
            return _llm_summary(llm, text, fields, risk, dt, redact)
        except (ProviderError, ValueError) as exc:
            log.warning("LLM summary failed (%s); falling back to extractive", exc)
    content, points = extractive.summarize(text, fields, risk, dt)  # local: no redaction
    return SummaryResult(
        content=rehydrate(content),
        key_points=tuple(rehydrate(p) for p in points),
        provider=EXTRACTIVE,
        model=get_settings().embedding_model,
        prompt_version="extractive_summary_v1",
    )


def _llm_summary(
    llm: LLMProvider,
    text: DocumentText,
    fields: dict[str, FieldResult],
    risk: RiskResult | None,
    dt: str,
    redact: bool | None = None,
) -> SummaryResult:
    red = _external_redactor(redact)
    body = red.redact(text.full_text())
    fvals = {k: red.redact(_fmt(f.value)) for k, f in fields.items() if f.value not in (None, "", [])}
    rinfo = None
    if risk is not None:
        rinfo = {
            "level": risk.level,
            "score": round(risk.score),
            "findings": [f"{f.title} ({f.severity}): {red.redact(f.explanation)}" for f in risk.findings[:6]],
        }
    tin = tout = 0
    if count_tokens(body) > MAX_CONTEXT_TOKENS:  # map-reduce
        parts: list[str] = []
        cur = ""
        for page in body.split(DocumentText.PAGE_SEP):
            if cur and count_tokens(cur + page) > MAP_PART_TOKENS:
                parts.append(cur)
                cur = ""
            cur += page + "\n"
        parts.append(cur)
        partials = []
        for i, part in enumerate(parts, start=1):
            s, u = prompts.render(
                "summary_map_v1", part=i, parts=len(parts), doc_type=dt, text=part[: MAP_PART_TOKENS * 5]
            )
            r = llm.complete([Message("system", s), Message("user", u)], max_tokens=600)
            partials.append(r.text)
            tin += r.input_tokens or 0
            tout += r.output_tokens or 0
        body = "\n\n".join(partials)
    s, u = prompts.render("summary_v1", doc_type=dt, fields=fvals, risk=rinfo, text=body)
    r = llm.complete([Message("system", s), Message("user", u)], max_tokens=900, json_mode=True)
    tin += r.input_tokens or 0
    tout += r.output_tokens or 0
    raw = r.text.strip()
    raw = re.sub(r"^```(?:json)?|```$", "", raw).strip()
    try:
        data = json.loads(raw)
        summary = str(data.get("summary", "")).strip()
        points = [str(p) for p in data.get("key_points", []) if str(p).strip()]
    except json.JSONDecodeError:
        summary, points = raw, []
    if not summary:
        raise ValueError("empty summary from provider")
    return SummaryResult(
        content=red.rehydrate(summary),
        key_points=tuple(red.rehydrate(p) for p in points),
        provider=llm.name,
        model=r.model,
        prompt_version="summary_v1",
        input_tokens=tin or None,
        output_tokens=tout or None,
    )


# ---------------------------------------------------------------------------- answers
def _context(chunks: Sequence[RetrievedChunk]) -> list[RetrievedChunk]:
    out: list[RetrievedChunk] = []
    total = 0
    for c in chunks:
        t = count_tokens(c.text)
        if out and total + t > MAX_CONTEXT_TOKENS:
            break
        out.append(c)
        total += t
    return out


def _answer_messages(
    question: str, chunks: Sequence[RetrievedChunk], history: Sequence[tuple[str, str]], red: Redactor
) -> list[Message]:
    view = [{"filename": c.filename, "page_number": c.page_number, "text": red.redact(c.text)} for c in chunks]
    hist = [(r, red.redact(c)) for r, c in list(history)[-6:]]
    s, u = prompts.render("rag_answer_v1", chunks=view, history=hist, question=red.redact(question))
    return [Message("system", s), Message("user", u)]


def answer(
    question: str,
    chunks: Sequence[RetrievedChunk],
    history: Sequence[tuple[str, str]] = (),
    provider: str | None = None,
    redact: bool | None = None,
) -> AnswerResult:
    ctx = _context(_restore_chunks(chunks))
    question = unredact(question)
    history = [(r, unredact(c)) for r, c in history]
    llm = get_provider(provider)
    if llm is not None and ctx:
        red = _external_redactor(redact)
        try:
            r = llm.complete(_answer_messages(question, ctx, history, red), max_tokens=800)
            content, cited = finalize_citations(red.rehydrate(r.text), ctx)
            return AnswerResult(
                content=content,
                citations=tuple(cited),
                provider=llm.name,
                model=r.model,
                input_tokens=r.input_tokens,
                output_tokens=r.output_tokens,
            )
        except ProviderError as exc:
            log.warning("LLM answer failed (%s); falling back to extractive", exc)
    content, cited = extractive.answer(question, ctx, history)  # local: no redaction
    return AnswerResult(
        content=rehydrate(content), citations=tuple(cited), provider=EXTRACTIVE, model=get_settings().embedding_model
    )


def answer_stream(
    question: str,
    chunks: Sequence[RetrievedChunk],
    history: Sequence[tuple[str, str]] = (),
    provider: str | None = None,
    redact: bool | None = None,
) -> Iterator[str]:
    """Yield answer text pieces. Markers [n] refer to the order of ``chunks`` (invalid ones are dropped).

    Note: unlike ``answer()``, streamed markers are not renumbered; to obtain the final, renumbered content and
    citations, pass the concatenated stream to ``finalize_citations(text, chunks)``.
    """
    ctx = _context(_restore_chunks(chunks))
    question = unredact(question)
    history = [(r, unredact(c)) for r, c in history]
    llm = get_provider(provider)
    if llm is not None and ctx:
        red = _external_redactor(redact)
        filt = MarkerStreamFilter(len(ctx))
        hyd = StreamRehydrator(red)  # placeholders may be split across tokens
        try:
            for piece in llm.stream(_answer_messages(question, ctx, history, red), max_tokens=800):
                out = hyd.feed(filt.feed(piece))
                if out:
                    yield out
            tail = hyd.feed(filt.flush()) + hyd.flush()
            if tail:
                yield tail
            return
        except ProviderError as exc:
            log.warning("LLM stream failed (%s); falling back to extractive", exc)
    content, cited = extractive.answer(question, ctx, history)
    # map renumbered extractive markers back to positions in ``ctx`` so markers stay consistent with chunks
    pos = {id(c): i + 1 for i, c in enumerate(ctx)}
    content = _MARKER.sub(lambda m: f"[{pos[id(cited[int(m.group(1)) - 1])]}]", content)
    yield from re.findall(r"\S+\s*", rehydrate(content))


# ---------------------------------------------------------------------------- explanations
RECOMMEND = {
    "fraud": "Verify the document with the counterparty through a known contact before paying or approving it.",
    "financial": "Check the figures against the source records and request a corrected document if needed.",
    "compliance": "Confirm the dates and validity with the issuer and update the record before proceeding.",
    "contractual": "Have the clause reviewed by legal or procurement before signing or renewing.",
    "pii": "Restrict access to this document and consider redacting the sensitive values.",
    "quality": "Request a cleaner scan or the original electronic file and re-run processing.",
}


def explain_template(f: dict[str, Any]) -> str:
    title = f.get("title") or f.get("code", "Finding")
    sev = f.get("severity", "medium")
    cat = f.get("category", "compliance")
    parts = [f"{title} ({sev} severity, {cat}).", str(f.get("explanation") or "").strip()]
    ev = [e for e in (f.get("evidence") or []) if isinstance(e, dict) and e.get("text")]
    if ev:
        e = ev[0]
        where = f" on page {e['page_number']}" if e.get("page_number") else ""
        parts.append(f'Evidence{where}: "{str(e["text"])[:200]}".')
    parts.append(RECOMMEND.get(cat, "Review the finding before proceeding."))
    return " ".join(p for p in parts if p)


def _restore_finding(f: dict[str, Any]) -> dict[str, Any]:
    out = {k: unredact(v) if isinstance(v, str) else v for k, v in f.items()}
    ev = f.get("evidence")
    if isinstance(ev, list | tuple):
        out["evidence"] = [
            {k: unredact(v) if isinstance(v, str) else v for k, v in e.items()} if isinstance(e, dict) else e
            for e in ev
        ]
    return out


def explain_finding(finding: dict[str, Any], provider: str | None = None, redact: bool | None = None) -> str:
    finding = _restore_finding(finding)
    base = rehydrate(explain_template(finding))
    llm = get_provider(provider)
    if llm is None:
        return base
    red = _external_redactor(redact)
    ev = [red.redact(str(e.get("text", ""))) for e in (finding.get("evidence") or []) if isinstance(e, dict)][:4]
    s, u = prompts.render(
        "risk_explain_v1",
        title=finding.get("title", ""),
        code=finding.get("code", ""),
        category=finding.get("category", ""),
        severity=finding.get("severity", ""),
        source=finding.get("source", ""),
        explanation=red.redact(str(finding.get("explanation", ""))),
        evidence=ev,
    )
    try:
        r = llm.complete([Message("system", s), Message("user", u)], max_tokens=300)
        return red.rehydrate(r.text.strip()) or base
    except ProviderError as exc:
        log.warning("LLM explanation failed (%s); using template", exc)
        return base
