"""Deterministic extractive provider: selects real sentences from the documents by embedding similarity.

Used automatically when no LLM API key is configured (provider="extractive"). Every output sentence is
copied from the input text; only the short framing (e.g. the field headline) is templated from extracted
field values.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

import numpy as np

from intellidoc_ml.contracts import DocumentText, FieldResult, RetrievedChunk, RiskResult

NOT_FOUND = "I could not find this in the provided documents."
_STOP = set(
    [
        "a",
        "an",
        "the",
        "of",
        "to",
        "in",
        "on",
        "for",
        "and",
        "or",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "by",
        "with",
        "at",
        "from",
        "as",
        "that",
        "this",
        "these",
        "those",
        "it",
        "its",
        "what",
        "which",
        "who",
        "whom",
        "when",
        "where",
        "why",
        "how",
        "do",
        "does",
        "did",
        "can",
        "could",
        "should",
        "would",
        "will",
        "shall",
        "may",
        "might",
        "much",
        "many",
        "any",
        "there",
        "their",
        "please",
        "tell",
        "me",
        "about",
        "give",
        "show",
        "list",
    ]
)
_SENT_SPLIT = re.compile(r"(?<=[.!?;])\s+(?=[A-Z0-9(\"'])|\n+")


def split_sentences(text: str) -> list[tuple[str, int, int]]:
    out: list[tuple[str, int, int]] = []
    pos = 0
    for m in list(_SENT_SPLIT.finditer(text)) + [None]:
        end = m.start() if m is not None else len(text)
        raw = text[pos:end]
        s = " ".join(raw.split())
        if s:
            lead = len(raw) - len(raw.lstrip())
            out.append((s, pos + lead, end))
        pos = m.end() if m is not None else len(text)
    return out


def paragraphs(text: str) -> list[str]:
    """Re-join wrapped prose lines; table-like rows (cells separated by 2+ spaces) stay on their own."""
    out: list[str] = []
    buf: list[str] = []
    for line in text.split("\n"):
        s = line.strip()
        if not s or "  " in s:
            if buf:
                out.append(" ".join(buf))
                buf = []
            if s:
                out.append(s)
            continue
        buf.append(s)
    if buf:
        out.append(" ".join(buf))
    return out


def _content_words(text: str) -> set[str]:
    return {w[:6] for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOP and len(w) > 2}


def _encoder() -> Any:
    from intellidoc_ml.embeddings.encoder import get_encoder

    return get_encoder()


def _is_prose(s: str) -> bool:
    words = re.findall(r"[A-Za-z]{2,}", s)
    return len(words) >= 6 and "  " not in s


# ---------------------------------------------------------------------------- answers
_COMPARATIVE = re.compile(
    r"\b(compare|comparison|compared|versus|vs\.?|all|each|every|both|across|list|which\s+(?:of\s+the\s+)?"
    r"(?:invoices|documents|contracts|receipts|statements|ones|files)|how\s+many|total\s+of\s+all|sum\s+of|"
    r"differences?|highest|lowest|largest|smallest|most|least)\b",
    re.IGNORECASE,
)
_NAME_STOP = {"pdf", "docx", "jpg", "jpeg", "png", "tif", "tiff", "doc", "scan", "copy", "final", "new"}


def is_comparative(question: str) -> bool:
    """True for aggregate/comparative questions that legitimately span several documents."""
    return bool(_COMPARATIVE.search(question))


def _name_tokens(filename: str) -> set[str]:
    stem = filename.rsplit(".", 1)[0].lower()
    return {w[:6] for w in re.findall(r"[a-z]+", stem) if len(w) > 2 and w not in _NAME_STOP}


def _best_document(
    question: str, chunks: Sequence[RetrievedChunk], cands: list[tuple[str, int]], score: np.ndarray
) -> str:
    """Pick the document that best matches the question.

    doc score = best sentence score + 0.1 * best chunk retrieval score + 0.25 * normalised filename match.
    Filename tokens are weighted by how rare they are among the candidate filenames AND among the documents'
    text, so identifying words ("clean", "mismatch") count while generic content words ("invoice", "total") don't.
    """
    import math

    docs = list(dict.fromkeys(c.document_id for c in chunks))
    n = len(docs)
    names = {c.document_id: _name_tokens(c.filename) for c in chunks}
    text_words: dict[str, set[str]] = {}
    for c in chunks:
        text_words.setdefault(c.document_id, set()).update(_content_words(c.text))
    qw = _content_words(question)
    df_name = {t: sum(1 for d in docs if t in names[d]) for t in qw}
    df_text = {t: sum(1 for d in docs if t in text_words[d]) for t in qw}
    raw = {
        d: sum(math.log(1 + n / max(1, df_name[t])) * math.log(1 + n / (1 + df_text[t])) for t in qw & names[d])
        for d in docs
    }
    top_name = max(raw.values()) or 1.0
    best_sent = {d: -1.0 for d in docs}
    for (_, ci), sc in zip(cands, score, strict=True):
        d = chunks[ci].document_id
        best_sent[d] = max(best_sent[d], float(sc))
    best_chunk = {d: max(float(c.score) for c in chunks if c.document_id == d) for d in docs}
    total = {d: best_sent[d] + 0.1 * best_chunk[d] + 0.25 * raw[d] / top_name for d in docs}
    return max(docs, key=lambda d: (total[d], -docs.index(d)))


def answer(
    question: str,
    chunks: Sequence[RetrievedChunk],
    history: Sequence[tuple[str, str]] = (),
    max_sentences: int = 3,
    threshold: float = 0.38,
) -> tuple[str, list[RetrievedChunk]]:
    """Return (content with [n] markers, cited chunks in marker order)."""
    if not chunks or not question.strip():
        return NOT_FOUND, []
    query = question
    if history and len(_content_words(question)) < 3:  # short follow-up: add the previous user question
        prev = [c for r, c in history if r == "user"]
        if prev:
            query = prev[-1] + " " + question
    cands: list[tuple[str, int]] = []
    for ci, ch in enumerate(chunks):
        for para in paragraphs(ch.text):
            for s, _, _ in split_sentences(para):
                if len(re.findall(r"[A-Za-z0-9]{2,}", s)) >= 4:
                    cands.append((s, ci))
    if not cands:
        return NOT_FOUND, []
    enc = _encoder()
    q = enc.encode([query], kind="query")[0]
    vecs = enc.encode([c[0] for c in cands])
    cos = vecs @ q
    qw = _content_words(query)
    lex = np.array([len(qw & _content_words(s)) / max(1, len(qw)) for s, _ in cands])
    score = 0.7 * cos + 0.3 * lex
    doc_ids = list(dict.fromkeys(ch.document_id for ch in chunks))
    comparative = is_comparative(question)
    if len(doc_ids) > 1 and not comparative:
        # answer from the single best-matching document instead of mixing sentences from several
        best_doc = _best_document(question, chunks, cands, score)
        keep = np.array([chunks[ci].document_id == best_doc for _, ci in cands])
        score = np.where(keep, score, -1.0)
    order = np.argsort(-score, kind="stable")
    picked: list[int] = []
    if comparative and len(doc_ids) > 1:
        limit = max(max_sentences, min(6, len(doc_ids)))
        seen_docs: set[str] = set()
        for i in order:  # first pass: the best sentence of each document
            if score[i] < threshold or len(picked) >= limit:
                break
            d = chunks[cands[i][1]].document_id
            if d not in seen_docs:
                seen_docs.add(d)
                picked.append(int(i))
    else:
        for i in order:
            if score[i] < threshold or len(picked) >= max_sentences:
                break
            if any(float(vecs[i] @ vecs[j]) > 0.9 for j in picked):
                continue
            if picked and score[i] < score[picked[0]] - 0.15:
                break
            picked.append(int(i))
    if not picked:
        return NOT_FOUND, []
    cited: list[int] = []
    parts: list[str] = []
    for i in picked:
        s, ci = cands[i]
        if ci not in cited:
            cited.append(ci)
        n = cited.index(ci) + 1
        s = s if s[-1:] in ".!?" else s + "."
        parts.append(f"{s} [{n}]")
    return " ".join(parts), [chunks[ci] for ci in cited]


# ---------------------------------------------------------------------------- summaries
def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:,.2f}"
    if isinstance(v, list):
        return f"{len(v)} item(s)"
    return str(v)


HEADLINE_KEYS: dict[str, list[str]] = {
    "invoice": [
        "invoice_number",
        "vendor_name",
        "customer_name",
        "invoice_date",
        "due_date",
        "invoice_total",
        "currency",
    ],
    "receipt": ["merchant_name", "transaction_date", "total", "currency", "payment_method"],
    "purchase_order": ["po_number", "buyer_name", "vendor_name", "order_date", "total", "currency"],
    "bank_statement": [
        "bank_name",
        "account_holder",
        "statement_period_start",
        "statement_period_end",
        "opening_balance",
        "closing_balance",
    ],
    "contract": ["title", "party_a", "party_b", "effective_date", "term", "governing_law"],
    "id_document": ["document_type", "full_name", "document_number", "expiry_date"],
    "insurance_claim": ["claim_number", "policy_number", "claimant_name", "incident_date", "claim_amount"],
    "letter": ["sender", "recipient", "letter_date", "subject"],
    "other": ["title", "document_date", "organization"],
}


def _headline(doc_type: str, fields: dict[str, FieldResult]) -> str:
    keys = HEADLINE_KEYS.get(doc_type, [])
    parts = [
        f"{k.replace('_', ' ')}: {_fmt(fields[k].value)}"
        for k in keys
        if k in fields and fields[k].value not in (None, "", [])
    ]
    label = doc_type.replace("_", " ").capitalize()
    return f"{label} ({'; '.join(parts)})." if parts else f"{label}."


def summarize(
    text: DocumentText, fields: dict[str, FieldResult], risk: RiskResult | None, doc_type: str, max_sentences: int = 4
) -> tuple[str, list[str]]:
    sents: list[str] = []
    for page in text.pages:
        for para in paragraphs(page.text):
            for s, _, _ in split_sentences(para):
                if _is_prose(s) and s not in sents:
                    sents.append(s)
    chosen: list[str] = []
    if sents:
        enc = _encoder()
        vecs = enc.encode(sents)
        centroid = vecs.mean(axis=0)
        centroid /= np.linalg.norm(centroid) or 1.0
        rel = vecs @ centroid + np.linspace(0.06, 0.0, len(sents))  # mild lead bias
        selected: list[int] = []
        n_pick = min(max_sentences, max(1, len(sents) // 3 + 1))
        while len(selected) < n_pick:  # maximal marginal relevance
            best_i, best_v = -1, -1e9
            for i in range(len(sents)):
                if i in selected:
                    continue
                red = max((float(vecs[i] @ vecs[j]) for j in selected), default=0.0)
                v = 0.7 * float(rel[i]) - 0.3 * red
                if v > best_v:
                    best_i, best_v = i, v
            selected.append(best_i)
        chosen = [sents[i] for i in sorted(selected)]
    content = " ".join([_headline(doc_type, fields)] + chosen)
    points: list[str] = []
    for k in HEADLINE_KEYS.get(doc_type, []):
        f = fields.get(k)
        if f is not None and f.value not in (None, "", []):
            points.append(f"{k.replace('_', ' ').capitalize()}: {_fmt(f.value)}")
    if risk is not None:
        points.append(f"Risk level: {risk.level} ({risk.score:.0f}/100)")
        points += [f"Finding: {f.title} ({f.severity})" for f in risk.findings[:3]]
    return content, points[:10]
