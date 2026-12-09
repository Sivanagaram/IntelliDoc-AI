"""Entity extraction: spaCy en_core_web_sm NER merged with validated domain rules, mapped to page + bbox."""

from __future__ import annotations

import logging
import re
import threading
from typing import Any

from intellidoc_ml.contracts import DocumentText, EntityResult
from intellidoc_ml.nlp.normalize import parse_date, parse_money
from intellidoc_ml.nlp.patterns import PII_LABELS, RuleMatch, find_rule_entities
from intellidoc_ml.utils.spans import line_spans, locate_in_page

log = logging.getLogger(__name__)

SPACY_MODEL = "en_core_web_sm"
SPACY_LABELS = {"PERSON", "ORG", "GPE", "LOC", "DATE", "MONEY", "NORP"}
_LOCK = threading.Lock()
_NLP: Any = None
_MISSING: SpacyModelMissingError | None = None
MODEL_WHEEL = "https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl"


class SpacyModelMissingError(OSError):
    """spaCy or the en_core_web_sm model package is not installed in this environment."""


def get_nlp() -> Any:
    """Load (once) and return the spaCy pipeline. Raises SpacyModelMissingError with install instructions."""
    global _NLP, _MISSING
    with _LOCK:
        if _NLP is None:
            if _MISSING is not None:
                raise _MISSING
            try:
                import spacy

                _NLP = spacy.load(SPACY_MODEL, exclude=["lemmatizer", "parser", "attribute_ruler"])
            except (ImportError, OSError) as exc:
                _MISSING = SpacyModelMissingError(
                    f"spaCy model '{SPACY_MODEL}' is not installed ({exc}). Install it with "
                    f'`uv pip install -e "ml[nlp]"` (the nlp extra pins the model wheel) or '
                    f"`uv pip install {MODEL_WHEEL}`."
                )
                raise _MISSING from exc
            if "senter" in _NLP.pipe_names:
                _NLP.disable_pipe("senter")
            log.info("loaded spaCy %s (%s)", SPACY_MODEL, _NLP.pipe_names)
        return _NLP


def spacy_available() -> bool:
    try:
        get_nlp()
        return True
    except SpacyModelMissingError:
        return False


def reset_nlp_cache() -> None:
    """Forget a cached load failure/success (used by tests and after installing the model at runtime)."""
    global _NLP, _MISSING
    with _LOCK:
        _NLP, _MISSING = None, None


def spacy_version() -> str:
    try:
        from importlib.metadata import version

        return f"{SPACY_MODEL}-{version('en_core_web_sm')}"
    except Exception:  # pragma: no cover
        return SPACY_MODEL


# Form-label vocabulary that the small spaCy model often tags as PERSON/ORG.
LABEL_WORDS = {
    "invoice",
    "date",
    "name",
    "phone",
    "tel",
    "bill",
    "to",
    "from",
    "total",
    "number",
    "no",
    "claimant",
    "usd",
    "eur",
    "gbp",
    "inr",
    "description",
    "qty",
    "amount",
    "subtotal",
    "tax",
    "vat",
    "due",
    "repair",
    "receipt",
    "statement",
    "balance",
    "account",
    "holder",
    "email",
    "address",
    "policy",
    "claim",
    "signature",
    "by",
    "po",
    "iban",
    "swift",
    "bic",
    "payment",
    "details",
    "bank",
    "period",
    "sex",
    "height",
    "eyes",
    "license",
    "expiry",
    "issue",
    "birth",
    "of",
    "and",
    "the",
    "agreement",
    "customer",
    "supplier",
    "vendor",
    "order",
    "ship",
    "auth",
}


def _strip_label_words(text: str, s: int, e: int) -> tuple[int, int]:
    words = list(re.finditer(r"\S+", text[s:e]))
    while words and words[-1].group(0).lower().strip(".,:;") in LABEL_WORDS:
        words.pop()
    while words and words[0].group(0).lower().strip(".,:;") in LABEL_WORDS:
        words.pop(0)
    if not words:
        return s, s
    return s + words[0].start(), s + words[-1].end()


_BREAK = re.compile(r"\n| {2,}|\|")


def _trim_span(text: str, s: int, e: int) -> tuple[int, int]:
    """Cut a spaCy span at the first row/cell break so entities never cross OCR lines."""
    sub = text[s:e]
    m = _BREAK.search(sub)
    if m and m.start() > 0:
        e = s + m.start()
    while e > s and text[e - 1] in " .,;:":
        e -= 1
    while s < e and text[s] in " .,;:":
        s += 1
    return s, e


def _spacy_entities(text: str) -> list[RuleMatch]:
    nlp = get_nlp()
    doc = nlp(text)
    out: list[RuleMatch] = []
    for ent in doc.ents:
        if ent.label_ not in SPACY_LABELS:
            continue
        s, e = _trim_span(text, ent.start_char, ent.end_char)
        if ent.label_ in ("PERSON", "ORG", "GPE", "LOC", "NORP"):
            s, e = _strip_label_words(text, s, e)
        raw = text[s:e]
        if len(raw) < 2 or not re.search(r"[A-Za-z0-9]", raw):
            continue
        norm: str | None = " ".join(raw.split())
        if ent.label_ == "DATE":
            if re.fullmatch(r"\d{1,4}", raw.strip()):
                continue  # bare number / year: not a usable date
            norm = parse_date(raw)
            if norm is None:
                continue
        elif ent.label_ == "MONEY":
            mm = parse_money(raw)
            if mm is None:
                continue
            norm = f"{mm[0]:.2f} {mm[1]}" if mm[1] else f"{mm[0]:.2f}"
        elif ent.label_ in ("PERSON", "ORG") and (raw.isdigit() or len(raw) > 80):
            continue
        out.append(RuleMatch(ent.label_, s, e, raw, norm, 0.75))
    return out


_WARNED = threading.Event()


def extract_entities(text: DocumentText) -> list[EntityResult]:
    """Rule entities + spaCy NER. If the spaCy model is missing, degrade to rule-only entities with a warning
    (set ML_SPACY_REQUIRED=1 to raise SpacyModelMissingError instead)."""
    import os

    use_spacy = True
    try:
        get_nlp()
    except SpacyModelMissingError as exc:
        if os.environ.get("ML_SPACY_REQUIRED") == "1":
            raise
        use_spacy = False
        if not _WARNED.is_set():
            _WARNED.set()
            log.warning("%s Falling back to rule-only entities (no PERSON/ORG/GPE).", exc)
    results: list[EntityResult] = []
    for page in text.pages:
        if not page.text.strip():
            continue
        rules = find_rule_entities(page.text)
        merged = list(rules)
        for se in _spacy_entities(page.text) if use_spacy else []:
            if any(not (se.end <= r.start or se.start >= r.end) for r in rules):
                continue
            merged.append(se)
        spans = line_spans(page)
        rule_ids = {id(r) for r in rules}
        for m in sorted(merged, key=lambda x: x.start):
            results.append(
                EntityResult(
                    label=m.label,
                    text=m.text,
                    normalized=m.normalized,
                    page_number=page.page_number,
                    char_start=m.start,
                    char_end=m.end,
                    bbox=locate_in_page(spans, m.start, m.end),
                    confidence=round(m.confidence * (0.5 + 0.5 * page.confidence), 4),
                    is_pii=m.label in PII_LABELS,
                    source="rule" if id(m) in rule_ids else "spacy",
                )
            )
    return results
