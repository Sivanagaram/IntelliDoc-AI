"""Shared field-extraction machinery: anchor/label proximity search, typed parsing and table parsing."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from intellidoc_ml.contracts import BBox, FieldResult
from intellidoc_ml.nlp.field_extractors.layout_index import Cell, LayoutIndex, Row
from intellidoc_ml.nlp.field_extractors.schemas import FieldSpec
from intellidoc_ml.nlp.normalize import DATE_PATTERN, detect_currency, parse_amount, parse_date
from intellidoc_ml.utils.bbox import union, x_overlap

MONEY_SHAPE = re.compile(
    r"^\(?-?\s*(?:[A-Z]{3}\s?|US\$|C\$|A\$|[$€£₹¥]|Rs\.?\s?)?\s*-?\d[\d,.' ]*\)?\s*(?:[A-Z]{3})?\s*(?:CR|DR)?$", re.I
)
LABELISH = re.compile(r"^[A-Za-z][A-Za-z ./#()%-]{1,40}:\s*$")
_DATE_RE = re.compile(DATE_PATTERN, re.I)


@dataclass
class Candidate:
    value: Any
    page: int
    bbox: BBox | None
    confidence: float
    order: tuple[int, int] = (0, 0)


def typed_value(ftype: str, raw: str) -> Any:
    raw = raw.strip()
    if not raw:
        return None
    if ftype in ("money", "number"):
        if not MONEY_SHAPE.match(raw):
            return None
        return parse_amount(raw)
    if ftype == "date":
        m = _DATE_RE.search(raw)
        return parse_date(m.group(0)) if m else None
    if LABELISH.match(raw):
        return None
    return " ".join(raw.split()).strip(" :;,")


def anchor_candidates(idx: LayoutIndex, spec: FieldSpec) -> list[Candidate]:
    out: list[Candidate] = []
    for ai, anchor in enumerate(spec.anchors):
        rx = re.compile(rf"^\W*(?:{anchor})\s*(?:\([^)]*\))?\s*[:#\-]?\s*(.*)$", re.I)
        for pno, ri, row in idx.all_rows():
            for cell in row.cells:
                m = rx.match(cell.text)
                if not m:
                    continue
                pconf = 0.5 + 0.5 * idx.page_conf.get(pno, 1.0)
                spec_w = max(0.6, 1.0 - 0.05 * ai)
                options: list[tuple[str, int, int, float]] = []
                rest = m.group(1)
                if rest.strip():
                    s = cell.start + m.start(1)
                    options.append((rest, s, cell.end, 0.92))
                nxt = idx.right_of(pno, ri, cell)
                if nxt is not None and nxt.bbox[0] - cell.bbox[2] < 0.85:
                    options.append((nxt.text, nxt.start, nxt.end, 0.88))
                bel = idx.below(pno, ri, cell)
                if bel is not None:
                    options.append((bel.text, bel.start, bel.end, 0.72))
                for raw, s, e, pos_conf in options:
                    val = typed_value(spec.type, raw)
                    if val is None:
                        continue
                    conf = pos_conf * spec_w * pconf
                    if spec.entity and idx.entities_in(pno, s, e, spec.entity):
                        conf = min(0.99, conf + 0.05)
                        if spec.type == "string" and spec.entity not in ("ORG", "PERSON"):
                            ent = idx.entities_in(pno, s, e, spec.entity)[0]
                            val, s, e = ent.normalized or ent.text, ent.char_start, ent.char_end
                    out.append(Candidate(val, pno, idx.bbox_of(pno, s, e), round(conf, 4), (pno, ri)))
                    break
    return out


def best(cands: list[Candidate]) -> Candidate | None:
    if not cands:
        return None
    return sorted(cands, key=lambda c: (-c.confidence, c.order))[0]


def entity_candidate(
    idx: LayoutIndex, label: str, ftype: str, conf: float, page: int | None = None, max_y: float | None = None
) -> Candidate | None:
    e = idx.first_entity(label, page=page, max_y=max_y)
    if e is None:
        return None
    if ftype == "money":
        val: Any = parse_amount(e.normalized or e.text)
    elif ftype == "date":
        val = e.normalized
    else:
        val = e.normalized or e.text
    if val is None:
        return None
    return Candidate(val, e.page_number, e.bbox, round(conf * e.confidence, 4))


def regex_candidate(
    idx: LayoutIndex,
    pattern: str,
    group: int | str = 1,
    conf: float = 0.8,
    ftype: str = "string",
    flags: int = re.IGNORECASE,
) -> Candidate | None:
    hit = idx.regex(pattern, flags)
    if hit is None:
        return None
    m, pno = hit
    raw = m.group(group)
    if raw is None:
        return None
    val = typed_value(ftype, raw) if ftype != "string" else " ".join(raw.split()).strip(" .,;:")
    if val is None or val == "":
        return None
    s, e = m.span(group)
    return Candidate(val, pno, idx.bbox_of(pno, s, e), round(conf * (0.5 + 0.5 * idx.page_conf.get(pno, 1)), 4))


def header_cell_candidate(idx: LayoutIndex, conf: float = 0.7, skip: re.Pattern[str] | None = None) -> Candidate | None:
    """The top-most, left-most text on page 1 that is not a document-type keyword (vendor/merchant/bank)."""
    rows = idx.rows.get(1) or []
    for row in rows[:4]:
        for cell in row.cells:
            t = cell.text.strip()
            if skip is not None and skip.search(t):
                continue
            if len(t) < 3 or not re.search(r"[A-Za-z]{3}", t) or _DATE_RE.search(t) or "@" in t:
                continue
            c = conf
            if idx.entities_in(1, cell.start, cell.end, "ORG"):
                c = min(0.95, c + 0.1)
            return Candidate(" ".join(t.split()), 1, cell.bbox, round(c * (0.5 + 0.5 * idx.page_conf.get(1, 1)), 4))
    return None


def currency_of(idx: LayoutIndex, near: Candidate | None) -> Candidate | None:
    texts: list[str] = []
    if near is not None and near.bbox is not None:
        for pno, _, row in idx.all_rows():
            if pno == near.page and row.bbox[1] <= near.bbox[3] and row.bbox[3] >= near.bbox[1]:
                texts.append(row.text)
    cur = detect_currency(" ".join(texts)) if texts else None
    if cur:
        return Candidate(cur, near.page if near else 1, near.bbox if near else None, 0.9)
    found: Counter[str] = Counter()
    for e in idx.entities:
        if e.label == "MONEY" and e.normalized and " " in e.normalized:
            found[e.normalized.split()[-1]] += 1
    if found:
        return Candidate(found.most_common(1)[0][0], 1, None, 0.75)
    cur = detect_currency(idx.doc.full_text()[:4000])
    return Candidate(cur, 1, None, 0.55) if cur else None


# ---------------------------------------------------------------------------- tables
COLUMN_SYNONYMS: dict[str, str] = {
    r"description|item|product|service|details|particulars|narration|transaction": "description",
    r"qty|quantity|hours|units|hrs": "quantity",
    r"unit\s*price|unit\s*cost|rate|price|cost": "unit_price",
    r"amount|line\s*total|total|net": "amount",
    r"date|txn\s*date|value\s*date": "date",
    r"debit|withdrawals?|dr|paid\s*out": "debit",
    r"credit|deposits?|cr|paid\s*in": "credit",
    r"balance": "balance",
}
STOP_ROW = re.compile(
    r"^\s*(sub[\s-]?total|total|grand\s*total|closing\s*balance|amount\s*due|balance\s*due|tax|vat)\b", re.I
)
NUMERIC_COLS = {"quantity", "unit_price", "amount", "debit", "credit", "balance"}


def _header_map(row: Row) -> dict[int, str] | None:
    m: dict[int, str] = {}
    for i, c in enumerate(row.cells):
        t = c.text.strip().lower().rstrip(":")
        for rx, name in COLUMN_SYNONYMS.items():
            if re.fullmatch(rf"(?:{rx})(?:\s*\(.*\))?", t) and name not in m.values():
                m[i] = name
                break
    names = set(m.values())
    if len(m) >= 2 and ("description" in names or "date" in names) and names & NUMERIC_COLS:
        return m
    return None


def _assign(row: Row, header: Row, hmap: dict[int, str]) -> dict[str, list[Cell]]:
    cols: dict[str, list[Cell]] = {}
    hcells = [(header.cells[i], name) for i, name in hmap.items()]
    for c in row.cells:
        scored = []
        for hc, name in hcells:
            ov = x_overlap(c.bbox, hc.bbox)
            dist = min(abs(c.bbox[0] - hc.bbox[0]), abs(c.bbox[2] - hc.bbox[2]))
            scored.append((-ov, dist, name))
        scored.sort()
        cols.setdefault(scored[0][2], []).append(c)
    return cols


def parse_table(
    idx: LayoutIndex, item_cols: tuple[str, ...]
) -> tuple[list[dict[str, Any]], BBox | None, int | None, float]:
    """Find the first header row with known column names and parse subsequent rows into dicts."""
    for pno, ri, row in idx.all_rows():
        hmap = _header_map(row)
        if hmap is None:
            continue
        items: list[dict[str, Any]] = []
        boxes: list[BBox | None] = [row.bbox]
        confs: list[float] = []
        rows = idx.rows[pno]
        gap_rows = 0
        for r in rows[ri + 1 :]:
            if STOP_ROW.match(r.cells[0].text) or (len(r.cells) <= 2 and any(STOP_ROW.match(c.text) for c in r.cells)):
                break
            cols = _assign(r, row, hmap)
            item: dict[str, Any] = {}
            for name, cells in cols.items():
                raw = " ".join(c.text for c in cells)
                if name in NUMERIC_COLS:
                    item[name] = parse_amount(raw) if MONEY_SHAPE.match(raw.strip()) else None
                elif name == "date":
                    m = _DATE_RE.search(raw)
                    item[name] = parse_date(m.group(0)) if m else raw.strip()
                else:
                    item[name] = " ".join(raw.split())
            nums = [k for k in NUMERIC_COLS if item.get(k) is not None]
            if not nums:
                gap_rows += 1
                if gap_rows >= 2:
                    break
                continue
            gap_rows = 0
            items.append({k: item.get(k) for k in item_cols if k in item or k in hmap.values()})
            boxes.append(r.bbox)
            confs.append(sum(c.confidence for c in r.cells) / len(r.cells))
        if items:
            conf = 0.85 * (sum(confs) / len(confs))
            return items, union(boxes), pno, round(conf, 4)
    return [], None, None, 0.0


RECEIPT_ITEM = re.compile(r"^(?:(?P<qty>\d+)\s*[xX@]\s*)?(?P<desc>.*[A-Za-z].*?)$")


def parse_headerless_items(idx: LayoutIndex) -> tuple[list[dict[str, Any]], BBox | None, int | None, float]:
    """Receipt-style items: rows of 'desc ... amount' located above the subtotal/total row."""
    for pno, rows in idx.rows.items():
        stop = next((i for i, r in enumerate(rows) if STOP_ROW.match(r.cells[0].text)), None)
        if stop is None:
            continue
        items: list[dict[str, Any]] = []
        boxes: list[BBox | None] = []
        confs: list[float] = []
        for r in reversed(rows[:stop]):
            if len(r.cells) < 2:
                if items:
                    break
                continue
            last = r.cells[-1].text.strip()
            desc_txt = " ".join(c.text for c in r.cells[:-1])
            m = RECEIPT_ITEM.match(desc_txt.strip())
            if not MONEY_SHAPE.match(last) or m is None or _DATE_RE.search(desc_txt) or ":" in desc_txt:
                if items:
                    break
                continue
            items.append(
                {
                    "description": m.group("desc").strip(),
                    "quantity": float(m.group("qty")) if m.group("qty") else 1.0,
                    "amount": parse_amount(last),
                }
            )
            boxes.append(r.bbox)
            confs.append(sum(c.confidence for c in r.cells) / len(r.cells))
        if items:
            items.reverse()
            return items, union(boxes), pno, round(0.75 * sum(confs) / len(confs), 4)
    return [], None, None, 0.0


def to_result(spec: FieldSpec, cand: Candidate | None) -> FieldResult:
    if cand is None:
        return FieldResult(key=spec.key, value=None, value_type=spec.type, page_number=None, bbox=None, confidence=0.0)
    return FieldResult(
        key=spec.key,
        value=cand.value,
        value_type=spec.type,
        page_number=cand.page,
        bbox=cand.bbox,
        confidence=round(min(0.99, max(0.0, cand.confidence)), 4),
    )
