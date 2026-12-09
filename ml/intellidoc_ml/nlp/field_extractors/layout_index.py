"""Geometric index over OCR lines (rows of cells with char spans) used by the field extractors."""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass

from intellidoc_ml.contracts import BBox, DocumentText, EntityResult
from intellidoc_ml.utils.bbox import height, union, x_overlap, y_center, y_overlap
from intellidoc_ml.utils.spans import line_spans, locate_in_page


@dataclass(frozen=True)
class Cell:
    text: str
    bbox: BBox
    confidence: float
    page: int
    start: int  # char offsets within the page text
    end: int


@dataclass
class Row:
    cells: list[Cell]

    @property
    def bbox(self) -> BBox:
        b = union(c.bbox for c in self.cells)
        assert b is not None
        return b

    @property
    def text(self) -> str:
        return "  ".join(c.text for c in self.cells)


class LayoutIndex:
    def __init__(self, text: DocumentText, entities: list[EntityResult] | tuple[EntityResult, ...] = ()) -> None:
        self.doc = text
        self.entities = list(entities)
        self.page_conf = {p.page_number: p.confidence for p in text.pages}
        self.page_text = {p.page_number: p.text for p in text.pages}
        self.spans = {p.page_number: line_spans(p) for p in text.pages}
        self.rows: dict[int, list[Row]] = {}
        heights: list[float] = []
        for p in text.pages:
            cells = [
                Cell(sp.line.text, sp.line.bbox, sp.line.confidence, p.page_number, sp.start, sp.end)
                for sp in self.spans[p.page_number]
            ]
            self.rows[p.page_number] = _rows(cells)
            heights += [height(c.bbox) for c in cells if height(c.bbox) > 0]
        self.median_h = statistics.median(heights) if heights else 0.012

    # ------------------------------------------------------------------ navigation
    def all_rows(self) -> list[tuple[int, int, Row]]:
        return [(pno, i, r) for pno, rows in self.rows.items() for i, r in enumerate(rows)]

    def right_of(self, pno: int, ri: int, cell: Cell) -> Cell | None:
        row = self.rows[pno][ri]
        cands = [c for c in row.cells if c.bbox[0] >= cell.bbox[2] - 0.002 and c is not cell]
        return min(cands, key=lambda c: c.bbox[0]) if cands else None

    def below(self, pno: int, ri: int, cell: Cell, max_rows: int = 2) -> Cell | None:
        rows = self.rows[pno]
        for rj in range(ri + 1, min(len(rows), ri + 1 + max_rows)):
            r = rows[rj]
            if r.bbox[1] - rows[rj - 1].bbox[3] > 3 * self.median_h:
                return None
            over = [c for c in r.cells if x_overlap(c.bbox, cell.bbox) > 0 or abs(c.bbox[0] - cell.bbox[0]) < 0.02]
            if over:
                return min(over, key=lambda c: abs(c.bbox[0] - cell.bbox[0]))
        return None

    def rows_below(self, pno: int, ri: int, max_rows: int = 6) -> list[Row]:
        rows = self.rows[pno]
        out: list[Row] = []
        prev = rows[ri]
        for rj in range(ri + 1, min(len(rows), ri + 1 + max_rows)):
            r = rows[rj]
            if r.bbox[1] - prev.bbox[3] > 1.5 * self.median_h and out:
                break
            out.append(r)
            prev = r
        return out

    def bbox_of(self, pno: int, start: int, end: int) -> BBox | None:
        return locate_in_page(self.spans[pno], start, end)

    def entities_in(self, pno: int, start: int, end: int, label: str | None = None) -> list[EntityResult]:
        return [
            e
            for e in self.entities
            if e.page_number == pno
            and e.char_start < end
            and e.char_end > start
            and (label is None or e.label == label)
        ]

    def first_entity(self, label: str, page: int | None = None, max_y: float | None = None) -> EntityResult | None:
        for e in self.entities:
            if e.label != label or (page is not None and e.page_number != page):
                continue
            if max_y is not None and (e.bbox is None or e.bbox[1] > max_y):
                continue
            return e
        return None

    def regex(self, pattern: str, flags: int = re.IGNORECASE) -> tuple[re.Match[str], int] | None:
        for p in self.doc.pages:
            m = re.search(pattern, p.text, flags)
            if m:
                return m, p.page_number
        return None


def _rows(cells: list[Cell]) -> list[Row]:
    cells = sorted(cells, key=lambda c: (y_center(c.bbox), c.bbox[0]))
    rows: list[Row] = []
    for c in cells:
        if rows:
            rb = rows[-1].bbox
            h = min(height(rb), height(c.bbox)) or 1e-6
            if y_overlap(rb, c.bbox) / h >= 0.5:
                rows[-1].cells.append(c)
                continue
        rows.append(Row([c]))
    for r in rows:
        r.cells.sort(key=lambda c: c.bbox[0])
    return rows
