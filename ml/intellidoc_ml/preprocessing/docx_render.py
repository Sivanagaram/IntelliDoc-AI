"""DOCX -> PageImage: python-docx text extraction + a simple Pillow page rendering with line boxes."""

from __future__ import annotations

import io
import textwrap
from typing import Any

from intellidoc_ml.contracts import OCRLine, PageImage
from intellidoc_ml.utils.bbox import normalise

PAGE_W, PAGE_H, DPI = 1700, 2200, 200  # US letter at 200 DPI
MARGIN = 150
FONT_PX = 30
LINE_PX = 44
WRAP_CHARS = 88


def _font(size: int) -> Any:
    from PIL import ImageFont

    for name in ("arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def docx_paragraphs(data: bytes) -> list[str]:
    import docx

    d = docx.Document(io.BytesIO(data))
    out: list[str] = []
    body = d.element.body
    for child in body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            text = "".join(t.text or "" for t in child.iter() if t.tag.endswith("}t"))
            out.append(text)
        elif tag == "tbl":
            for tr in child.iter():
                if not tr.tag.endswith("}tr"):
                    continue
                cells = []
                for tc in tr.iter():
                    if tc.tag.endswith("}tc"):
                        cells.append(" ".join((t.text or "") for t in tc.iter() if t.tag.endswith("}t")).strip())
                out.append("    ".join(c for c in cells if c))
    return out


def docx_to_pages(data: bytes) -> list[PageImage]:
    from PIL import Image, ImageDraw

    paragraphs = docx_paragraphs(data)
    font = _font(FONT_PX)
    wrapped: list[str] = []
    for p in paragraphs:
        if not p.strip():
            wrapped.append("")
            continue
        wrapped.extend(textwrap.wrap(p, WRAP_CHARS) or [""])
    lines_per_page = (PAGE_H - 2 * MARGIN) // LINE_PX
    pages: list[PageImage] = []
    chunks = [wrapped[i : i + lines_per_page] for i in range(0, max(1, len(wrapped)), lines_per_page)]
    for pno, chunk in enumerate(chunks, start=1):
        img = Image.new("RGB", (PAGE_W, PAGE_H), "white")
        draw = ImageDraw.Draw(img)
        lines: list[OCRLine] = []
        y = MARGIN
        for txt in chunk:
            if txt:
                draw.text((MARGIN, y), txt, fill="black", font=font)
                x0, y0, x1, y1 = draw.textbbox((MARGIN, y), txt, font=font)
                lines.append(OCRLine(text=txt, bbox=normalise(x0, y0, x1, y1, PAGE_W, PAGE_H), confidence=1.0))
            y += LINE_PX
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        native = "\n".join(ln.text for ln in lines)
        pages.append(
            PageImage(
                page_number=pno,
                width_px=PAGE_W,
                height_px=PAGE_H,
                dpi=DPI,
                png_bytes=buf.getvalue(),
                native_text=native or None,
                native_lines=tuple(lines),
            )
        )
    return pages
