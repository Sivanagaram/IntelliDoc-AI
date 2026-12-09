"""Layout-aware chunker: OCR rows as units, <= max_tokens per chunk, overlap, never crosses pages."""

from __future__ import annotations

import re

from intellidoc_ml.contracts import BBox, Chunk, DocumentText
from intellidoc_ml.ocr.layout import CELL_SEP, build_rows
from intellidoc_ml.utils.bbox import union

_TOKEN_RE = re.compile(r"\w+|[^\w\s]")


def count_tokens(text: str) -> int:
    """Approximate word-piece token count (words + punctuation, long words split ~ every 6 chars)."""
    return sum(1 + (len(t) - 1) // 6 for t in _TOKEN_RE.findall(text))


def _split_long(text: str, max_tokens: int) -> list[str]:
    words = text.split()
    out: list[str] = []
    cur: list[str] = []
    for w in words:
        cur.append(w)
        if count_tokens(" ".join(cur)) >= max_tokens:
            out.append(" ".join(cur))
            cur = []
    if cur:
        out.append(" ".join(cur))
    return out


def chunk_document(text: DocumentText, max_tokens: int = 256, overlap_tokens: int = 32) -> list[Chunk]:
    chunks: list[Chunk] = []
    for page in text.pages:
        units: list[tuple[str, BBox | None, int]] = []
        for block in page.blocks:
            for row in build_rows(block.lines):
                t = CELL_SEP.join(c.text for c in row)
                bb = union(c.bbox for c in row)
                n = count_tokens(t)
                if n > max_tokens:
                    for part in _split_long(t, max_tokens - overlap_tokens):
                        units.append((part, bb, count_tokens(part)))
                elif t.strip():
                    units.append((t, bb, n))
        if not units and page.text.strip():  # text without layout (defensive)
            units = [(p, None, count_tokens(p)) for p in _split_long(page.text, max_tokens - overlap_tokens)]
        i = 0
        while i < len(units):
            cur: list[tuple[str, BBox | None, int]] = []
            tokens = 0
            j = i
            while j < len(units) and (not cur or tokens + units[j][2] <= max_tokens):
                cur.append(units[j])
                tokens += units[j][2]
                j += 1
            body = "\n".join(u[0] for u in cur)
            chunks.append(
                Chunk(
                    index=len(chunks),
                    page_number=page.page_number,
                    text=body,
                    token_count=count_tokens(body),
                    bbox=union(u[1] for u in cur),
                )
            )
            if j >= len(units):
                break
            # overlap: step back over trailing units totalling ~overlap_tokens (at least one unit of progress)
            back, k = 0, j
            while k - 1 > i and back + units[k - 1][2] <= overlap_tokens:
                k -= 1
                back += units[k][2]
            i = k if k > i else j
    return chunks
