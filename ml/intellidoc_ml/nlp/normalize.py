"""Normalisers: dates -> ISO (YYYY-MM-DD), money -> (float, currency)."""

from __future__ import annotations

import datetime as dt
import re

CURRENCY_SYMBOLS = {
    "$": "USD",
    "US$": "USD",
    "€": "EUR",
    "£": "GBP",
    "₹": "INR",
    "C$": "CAD",
    "A$": "AUD",
    "¥": "JPY",
}
CURRENCY_CODES = {"USD", "EUR", "GBP", "INR", "CAD", "AUD", "JPY", "CHF", "SEK", "NOK", "DKK", "SGD", "AED", "ZAR"}

MONTHS = {
    m.lower(): i
    for i, m in enumerate(
        [
            "January",
            "February",
            "March",
            "April",
            "May",
            "June",
            "July",
            "August",
            "September",
            "October",
            "November",
            "December",
        ],
        start=1,
    )
}
MONTHS.update({k[:3]: v for k, v in list(MONTHS.items())})
MONTHS["sept"] = 9

_AMOUNT_RE = re.compile(r"-?\(?\d[\d,.' ]*\d\)?|-?\d")


def parse_amount(text: str) -> float | None:
    """Parse '1,234.56', '1.234,56', '(120.00)', '1 234,5' -> float. Returns None if no number."""
    m = _AMOUNT_RE.search(text.replace(" ", " "))
    if not m:
        return None
    s = m.group(0).strip()
    neg = s.startswith("-") or (s.startswith("(") and s.endswith(")"))
    s = s.strip("-()").replace("'", "").replace(" ", "")
    if "," in s and "." in s:
        decimal_comma = s.rfind(",") > s.rfind(".")
        s = s.replace(".", "").replace(",", ".") if decimal_comma else s.replace(",", "")
    elif "," in s:
        head, _, tail = s.rpartition(",")
        s = head.replace(",", "") + "." + tail if len(tail) == 2 else s.replace(",", "")
    elif s.count(".") > 1:
        head, _, tail = s.rpartition(".")
        s = head.replace(".", "") + ("." + tail if len(tail) == 2 else tail)
    try:
        v = float(s)
    except ValueError:
        return None
    return -v if neg else v


def detect_currency(text: str) -> str | None:
    up = text.upper()
    for code in CURRENCY_CODES:
        if re.search(rf"\b{code}\b", up):
            return code
    if re.search(r"\bRS\.?\s?\d", up):
        return "INR"
    for sym in sorted(CURRENCY_SYMBOLS, key=len, reverse=True):
        if sym in up:
            return CURRENCY_SYMBOLS[sym]
    return None


def parse_money(text: str) -> tuple[float, str | None] | None:
    v = parse_amount(text)
    if v is None:
        return None
    return v, detect_currency(text)


def _mk(y: int, m: int, d: int) -> str | None:
    if y < 100:
        y += 2000 if y < 70 else 1900
    try:
        return dt.date(y, m, d).isoformat()
    except ValueError:
        return None


def parse_date(text: str, dayfirst: bool | None = None) -> str | None:
    """Parse common date formats into ISO. Ambiguous a/b/yyyy is month-first unless a > 12 or dayfirst."""
    s = text.strip().strip(".,;:")
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        return _mk(int(m[1]), int(m[2]), int(m[3]))
    m = re.fullmatch(r"(\d{1,2})([-/.])(\d{1,2})\2(\d{2,4})", s)
    if m:
        a, b, y = int(m[1]), int(m[3]), int(m[4])
        if m[2] == "." or (dayfirst is True) or a > 12:
            return _mk(y, b, a)
        return _mk(y, a, b) or _mk(y, b, a)
    m = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?[\s-]+([A-Za-z]{3,9})\.?,?[\s-]+(\d{2,4})", s)
    if m and m[2].lower() in MONTHS:
        return _mk(int(m[3]), MONTHS[m[2].lower()], int(m[1]))
    m = re.fullmatch(r"([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})", s)
    if m and m[1].lower() in MONTHS:
        return _mk(int(m[3]), MONTHS[m[1].lower()], int(m[2]))
    try:
        from dateutil import parser as dparser

        if not re.search(r"\d", s) or len(s) > 40:
            return None
        d = dparser.parse(s, dayfirst=bool(dayfirst), fuzzy=False, default=dt.datetime(1900, 1, 1))
        if d.year == 1900:
            return None
        return d.date().isoformat()
    except (ValueError, OverflowError, ImportError):
        return None


DATE_PATTERN = (
    r"\b(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}"
    r"|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}"
    r"|\d{1,2}(?:st|nd|rd|th)?[\s-]+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?,?[\s-]+\d{2,4}"
    r"|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})\b"
)
