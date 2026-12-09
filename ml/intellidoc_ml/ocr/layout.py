"""Reading-order sort, row building and line -> block grouping.

Used for both PaddleOCR output and native (PDF/DOCX) text lines so that downstream code sees the
same structure regardless of the source. Page text is built row by row; cells in one visual row are
joined with two spaces (so table columns stay separable with ``\\s{2,}``), rows with ``\\n`` and blocks
with a blank line.
"""

from __future__ import annotations

import re
import statistics
from collections.abc import Sequence

from intellidoc_ml.contracts import OCRBlock, OCRLine, PageOCR
from intellidoc_ml.utils.bbox import height, union, y_center, y_overlap

CELL_SEP = "  "
_NUM_RE = re.compile(r"\d[\d,]*\.?\d*")


def _clean_line(ln: OCRLine) -> OCRLine | None:
    text = re.sub(r"[ \t ]+", " ", ln.text).strip()
    if not text:
        return None
    return OCRLine(text=text, bbox=ln.bbox, confidence=float(ln.confidence))


def build_rows(lines: Sequence[OCRLine]) -> list[list[OCRLine]]:
    """Cluster lines into visual rows (y-overlap), each row sorted left->right, rows top->bottom."""
    cleaned = [c for c in (_clean_line(ln) for ln in lines) if c is not None]
    cleaned.sort(key=lambda ln: (y_center(ln.bbox), ln.bbox[0]))
    rows: list[list[OCRLine]] = []
    for ln in cleaned:
        placed = False
        if rows:
            row = rows[-1]
            ref = union(r.bbox for r in row)
            assert ref is not None
            h = min(height(ref), height(ln.bbox)) or 1e-6
            if y_overlap(ref, ln.bbox) / h >= 0.5:
                row.append(ln)
                placed = True
        if not placed:
            rows.append([ln])
    for row in rows:
        row.sort(key=lambda ln: ln.bbox[0])
    return rows


def _split_columns(rows: list[list[OCRLine]]) -> list[list[list[OCRLine]]]:
    """Detect a two-column text layout via an x-histogram gutter. Returns row groups in reading order.

    Only triggers when most rows are single-cell and a clear empty vertical band exists, which keeps
    tables (multi-cell rows) intact.
    """
    lines = [ln for r in rows for ln in r]
    if len(lines) < 12:
        return [rows]
    bins = 50
    hist = [0] * bins
    for ln in lines:
        a, b = int(ln.bbox[0] * bins), int(min(0.9999, ln.bbox[2]) * bins)
        for i in range(max(0, a), min(bins, b + 1)):
            hist[i] += 1
    mid = range(int(bins * 0.35), int(bins * 0.65))
    gutter = [i for i in mid if hist[i] == 0]
    if not gutter:
        return [rows]
    g = (gutter[len(gutter) // 2] + 0.5) / bins
    left = [ln for ln in lines if ln.bbox[2] <= g]
    right = [ln for ln in lines if ln.bbox[0] >= g]
    if len(left) < 5 or len(right) < 5 or len(left) + len(right) != len(lines):
        return [rows]
    return [build_rows(left), build_rows(right)]


def _block_type(rows: list[list[OCRLine]], median_h: float, is_first: bool) -> str:
    multi = sum(1 for r in rows if len(r) >= 3 and sum(1 for c in r if _NUM_RE.search(c.text)) >= 1)
    if len(rows) >= 2 and multi >= max(2, int(0.5 * len(rows))):
        return "table"
    if len(rows) >= 2 and all(re.match(r"^\s*([-*•]|\d+[.)])\s+", r[0].text) for r in rows):
        return "list"
    if len(rows) == 1 and len(rows[0]) == 1:
        ln = rows[0][0]
        if len(ln.text) <= 60 and (height(ln.bbox) >= 1.35 * median_h or (is_first and ln.text.isupper())):
            return "title"
    return "text"


def group_blocks(lines: Sequence[OCRLine]) -> list[OCRBlock]:
    rows = build_rows(lines)
    if not rows:
        return []
    heights = [height(ln.bbox) for r in rows for ln in r if height(ln.bbox) > 0]
    median_h = statistics.median(heights) if heights else 0.01
    blocks: list[OCRBlock] = []
    for col_rows in _split_columns(rows):
        current: list[list[OCRLine]] = []
        prev_bottom: float | None = None
        prev_cells = 0
        for row in col_rows:
            rb = union(c.bbox for c in row)
            assert rb is not None
            gap = (rb[1] - prev_bottom) if prev_bottom is not None else 0.0
            tabular_switch = current and ((len(row) >= 3) != (prev_cells >= 3))
            if current and (gap > 1.2 * median_h or tabular_switch):
                blocks.append(_make_block(current, median_h, not blocks))
                current = []
            current.append(row)
            prev_bottom = rb[3]
            prev_cells = len(row)
        if current:
            blocks.append(_make_block(current, median_h, not blocks))
    return blocks


def _make_block(rows: list[list[OCRLine]], median_h: float, is_first: bool) -> OCRBlock:
    lines = tuple(ln for r in rows for ln in r)
    bb = union(ln.bbox for ln in lines)
    assert bb is not None
    return OCRBlock(type=_block_type(rows, median_h, is_first), bbox=bb, lines=lines)


def blocks_to_text(blocks: Sequence[OCRBlock]) -> str:
    parts: list[str] = []
    for b in blocks:
        rows = build_rows(b.lines)
        parts.append("\n".join(CELL_SEP.join(c.text for c in r) for r in rows))
    return "\n\n".join(parts)


def make_page(page_number: int, lines: Sequence[OCRLine], engine: str, language: str | None) -> PageOCR:
    blocks = group_blocks(lines)
    # Re-order lines inside each block so block.lines order == text order.
    ordered: list[OCRBlock] = []
    for b in blocks:
        rows = build_rows(b.lines)
        ordered.append(OCRBlock(type=b.type, bbox=b.bbox, lines=tuple(ln for r in rows for ln in r)))
    text = blocks_to_text(ordered)
    all_lines = [ln for b in ordered for ln in b.lines]
    if all_lines:
        total = sum(max(1, len(ln.text)) for ln in all_lines)
        conf = sum(ln.confidence * max(1, len(ln.text)) for ln in all_lines) / total
    else:
        conf = 0.0
    return PageOCR(
        page_number=page_number,
        text=text,
        blocks=tuple(ordered),
        confidence=round(float(conf), 4),
        engine=engine,
        language=language,
    )
