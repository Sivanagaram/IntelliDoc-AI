"""Map character offsets in a page's text back to OCR lines and bboxes."""

from __future__ import annotations

from dataclasses import dataclass

from intellidoc_ml.contracts import BBox, DocumentText, OCRLine, PageOCR
from intellidoc_ml.utils.bbox import union, x_slice


@dataclass(frozen=True)
class LineSpan:
    start: int
    end: int
    line: OCRLine
    block_index: int


def page_lines(page: PageOCR) -> list[OCRLine]:
    return [ln for b in page.blocks for ln in b.lines]


def line_spans(page: PageOCR) -> list[LineSpan]:
    """Find each OCR line inside page.text sequentially (robust to any separator scheme)."""
    spans: list[LineSpan] = []
    cursor = 0
    text = page.text
    for bi, block in enumerate(page.blocks):
        for ln in block.lines:
            if not ln.text:
                continue
            pos = text.find(ln.text, cursor)
            if pos < 0:
                pos = text.find(ln.text)
                if pos < 0:
                    continue
            spans.append(LineSpan(pos, pos + len(ln.text), ln, bi))
            cursor = pos + len(ln.text)
    return spans


def locate_in_page(spans: list[LineSpan], start: int, end: int) -> BBox | None:
    """Union bbox of the line fragments covering [start, end)."""
    boxes: list[BBox] = []
    for sp in spans:
        if sp.end <= start or sp.start >= end:
            continue
        n = max(1, sp.end - sp.start)
        fs = (max(start, sp.start) - sp.start) / n
        fe = (min(end, sp.end) - sp.start) / n
        boxes.append(x_slice(sp.line.bbox, fs, fe))
    return union(boxes)


def locate_global(text: DocumentText, start: int, end: int) -> tuple[int, int, int, BBox | None]:
    """Global offset in DocumentText.full_text() -> (page_number, local_start, local_end, bbox)."""
    sep = len(DocumentText.PAGE_SEP)
    offset = 0
    for page in text.pages:
        plen = len(page.text)
        if start < offset + plen or page is text.pages[-1]:
            ls, le = max(0, start - offset), max(0, min(plen, end - offset))
            return page.page_number, ls, le, locate_in_page(line_spans(page), ls, le)
        offset += plen + sep
    return 1, 0, 0, None
