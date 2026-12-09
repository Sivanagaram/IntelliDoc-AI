"""Regex/rule domain entity patterns with validation. Returns page-local spans."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from intellidoc_ml.nlp.normalize import DATE_PATTERN, parse_date, parse_money
from intellidoc_ml.nlp.validators import compact, gstin_valid, iban_valid, luhn_valid


@dataclass(frozen=True)
class RuleMatch:
    label: str
    start: int
    end: int
    text: str
    normalized: str | None
    confidence: float


ANCHOR_ID = r"(?:no\.?|number|num\.?|nr\.?|#|ref\.?)"
_ID_VALUE = r"([A-Z0-9][A-Z0-9\-/.]*\d[A-Z0-9\-/]*|\d[A-Z0-9\-/]*)"


@dataclass(frozen=True)
class Pattern:
    label: str
    regex: re.Pattern[str]
    group: int = 0
    validate: Callable[[str], bool] | None = None
    normalize: Callable[[str], str | None] | None = None
    confidence: float = 0.9
    anchor: re.Pattern[str] | None = None  # must occur within 40 chars before the match


def _norm_money(s: str) -> str | None:
    m = parse_money(s)
    if m is None:
        return None
    v, cur = m
    return f"{v:.2f} {cur}" if cur else f"{v:.2f}"


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def _upper_compact(s: str) -> str:
    return compact(s)


def _plain_id(s: str) -> str:
    return s.strip().strip(".,;:").upper()


I = re.IGNORECASE
PATTERNS: list[Pattern] = [
    Pattern(
        "EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), normalize=str.lower, confidence=0.99
    ),
    Pattern(
        "IBAN",
        re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?\b"),
        validate=iban_valid,
        normalize=_upper_compact,
        confidence=0.99,
    ),
    Pattern(
        "SWIFT",
        re.compile(r"\b([A-Z]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)\b"),
        group=1,
        anchor=re.compile(r"(swift|bic)", I),
        normalize=_upper_compact,
        confidence=0.95,
    ),
    Pattern(
        "CARD",
        re.compile(r"(?<![\d-])(?:\d[ -]?){12,18}\d(?![\d-])"),
        validate=luhn_valid,
        normalize=_digits,
        confidence=0.97,
    ),
    Pattern(
        "SSN", re.compile(r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b"), normalize=_digits, confidence=0.9
    ),
    Pattern(
        "GSTIN", re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b"), validate=gstin_valid, confidence=0.99
    ),
    Pattern("PAN", re.compile(r"\b[A-Z]{3}[PCHABGJLFT][A-Z]\d{4}[A-Z]\b"), confidence=0.85),
    Pattern(
        "VAT",
        re.compile(
            r"\b(?:ATU\d{8}|BE0?\d{9}|DE\d{9}|DK\d{8}|FR[A-HJ-NP-Z0-9]{2}\d{9}|GB\d{9}(?:\d{3})?|NL\d{9}B\d{2}"
            r"|IT\d{11}|ES[A-Z0-9]\d{7}[A-Z0-9]|IE\d{7}[A-W][A-I]?|SE\d{12}|PL\d{10}|PT\d{9})\b"
        ),
        anchor=re.compile(r"(vat|tax|ust|tva|iva|btw)", I),
        confidence=0.95,
    ),
    Pattern(
        "INVOICE_NO",
        re.compile(rf"\b(?:invoice|inv\.?|bill)\s*{ANCHOR_ID}\s*[:.]?\s*{_ID_VALUE}", I),
        group=1,
        normalize=_plain_id,
        confidence=0.92,
    ),
    Pattern(
        "INVOICE_NO",
        re.compile(r"\binvoice[ \t]+([A-Z]{1,6}[-/]?\d[A-Z0-9\-/]*)", I),
        group=1,
        normalize=_plain_id,
        confidence=0.7,
    ),
    Pattern(
        "PO_NO",
        re.compile(rf"\b(?:p\.?\s?o\b\.?|purchase\s+order)\s*{ANCHOR_ID}?\s*[:.]?\s*{_ID_VALUE}", I),
        group=1,
        normalize=_plain_id,
        confidence=0.9,
    ),
    Pattern(
        "POLICY_NO",
        re.compile(rf"\bpolicy\s*{ANCHOR_ID}\s*[:.]?\s*{_ID_VALUE}", I),
        group=1,
        normalize=_plain_id,
        confidence=0.92,
    ),
    Pattern(
        "CLAIM_NO",
        re.compile(rf"\bclaim\s*{ANCHOR_ID}\s*[:.]?\s*{_ID_VALUE}", I),
        group=1,
        normalize=_plain_id,
        confidence=0.92,
    ),
    Pattern(
        "ACCOUNT_NO",
        re.compile(r"\b(?:account|a/c|acct)\.?\s*(?:no\.?|number|#)\s*[:.]?\s*(\d[\d -]{5,}\d)", I),
        group=1,
        normalize=_digits,
        confidence=0.9,
    ),
    Pattern(
        "ID_NO",
        re.compile(
            r"\b(?:license|licence|passport|document|id|card)\s*(?:no\.?|number|#)\s*[:.]?\s*([A-Z0-9][A-Z0-9-]{4,})", I
        ),
        group=1,
        normalize=_plain_id,
        confidence=0.88,
    ),
    Pattern("DATE", re.compile(DATE_PATTERN, I), normalize=parse_date, confidence=0.92),
    Pattern(
        "MONEY",
        re.compile(
            r"(?:\b(?:USD|EUR|GBP|INR|CAD|AUD|CHF|JPY)\s?|US\$\s?|C\$\s?|A\$\s?|\bRs\.?\s?|[$€£₹¥]\s?)-?\d[\d,]*(?:\.\d{1,2})?"
            r"|\b\d{1,3}(?:,\d{3})+(?:\.\d{2})?(?:\s?(?:USD|EUR|GBP|INR|CAD|AUD))?\b"
            r"|\b\d+\.\d{2}(?:\s?(?:USD|EUR|GBP|INR|CAD|AUD))?\b"
        ),
        normalize=_norm_money,
        confidence=0.85,
    ),
]

# Labels considered PII (personal data). Sensitive = triggers PII_EXPOSURE.
PII_LABELS = {"PERSON", "EMAIL", "PHONE", "IBAN", "CARD", "SSN", "PAN", "ACCOUNT_NO", "ID_NO"}
SENSITIVE_LABELS = {"CARD", "SSN", "PAN"}
PRIORITY = [
    "EMAIL",
    "IBAN",
    "CARD",
    "SSN",
    "GSTIN",
    "VAT",
    "PAN",
    "SWIFT",
    "INVOICE_NO",
    "PO_NO",
    "POLICY_NO",
    "CLAIM_NO",
    "ACCOUNT_NO",
    "ID_NO",
    "DATE",
    "PHONE",
    "MONEY",
]


def _phone_matches(text: str) -> Iterator[RuleMatch]:
    try:
        import phonenumbers
    except ImportError:  # pragma: no cover
        return
    for region in ("US", "GB", "IN", "DE"):
        for m in phonenumbers.PhoneNumberMatcher(text, region, leniency=phonenumbers.Leniency.VALID):
            raw = m.raw_string
            if not re.search(r"[\s().+-]", raw) or len(re.sub(r"\D", "", raw)) < 7:
                continue
            if "  " in raw or "\n" in raw or re.search(r"\d\.\d{2}\b", raw):
                continue  # table cells / amounts, not a phone number
            norm = phonenumbers.format_number(m.number, phonenumbers.PhoneNumberFormat.E164)
            yield RuleMatch("PHONE", m.start, m.end, raw, norm, 0.85)


def find_rule_entities(text: str) -> list[RuleMatch]:
    out: list[RuleMatch] = []
    for p in PATTERNS:
        for m in p.regex.finditer(text):
            s, e = m.span(p.group)
            raw = m.group(p.group)
            if p.anchor is not None and not p.anchor.search(text[max(0, s - 40) : s]):
                continue
            if p.validate is not None and not p.validate(raw):
                continue
            norm = p.normalize(raw) if p.normalize else raw
            if p.label in ("DATE", "MONEY") and norm is None:
                continue
            conf = p.confidence
            if p.label == "MONEY" and not re.search(r"[$€£₹¥]|USD|EUR|GBP|INR|CAD|AUD|Rs", raw):
                conf = 0.6  # bare decimal
            out.append(RuleMatch(p.label, s, e, raw, norm, conf))
    out.extend(_phone_matches(text))
    return resolve_overlaps(out)


def resolve_overlaps(matches: list[RuleMatch]) -> list[RuleMatch]:
    rank = {lbl: i for i, lbl in enumerate(PRIORITY)}
    ordered = sorted(matches, key=lambda m: (rank.get(m.label, 99), -(m.end - m.start), -m.confidence, m.start))
    taken: list[RuleMatch] = []
    for m in ordered:
        if any(not (m.end <= t.start or m.start >= t.end) for t in taken):
            continue
        taken.append(m)
    return sorted(taken, key=lambda m: m.start)
