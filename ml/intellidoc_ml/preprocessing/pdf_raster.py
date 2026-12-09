"""PDF -> PageImage via pypdfium2: renders PNGs and extracts the native text layer with line boxes."""

from __future__ import annotations

import io
import logging

from intellidoc_ml.contracts import OCRLine, PageImage
from intellidoc_ml.utils.bbox import normalise

log = logging.getLogger(__name__)

MIN_NATIVE_CHARS = 50
MIN_PRINTABLE_RATIO = 0.90


def native_text_usable(text: str | None) -> bool:
    if not text:
        return False
    stripped = "".join(text.split())
    if len(stripped) < MIN_NATIVE_CHARS:
        return False
    printable = sum(1 for ch in stripped if ch.isprintable() and ch != "�")
    return printable / len(stripped) >= MIN_PRINTABLE_RATIO


def _native_lines(page: object, width_pt: float, height_pt: float) -> list[OCRLine]:
    import pypdfium2 as pdfium

    assert isinstance(page, pdfium.PdfPage)
    textpage = page.get_textpage()
    lines: list[OCRLine] = []
    try:
        n = textpage.count_rects()
        for i in range(n):
            left, bottom, right, top = textpage.get_rect(i)
            txt = textpage.get_text_bounded(left=left, bottom=bottom, right=right, top=top)
            txt = " ".join(txt.replace("\r", " ").replace("\n", " ").split())
            if not txt:
                continue
            bbox = normalise(left, height_pt - top, right, height_pt - bottom, width_pt, height_pt)
            lines.append(OCRLine(text=txt, bbox=bbox, confidence=1.0))
    finally:
        textpage.close()
    return lines


def pdf_to_pages(data: bytes, dpi: int = 200) -> list[PageImage]:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    pages: list[PageImage] = []
    try:
        for idx in range(len(pdf)):
            page = pdf[idx]
            try:
                width_pt, height_pt = page.get_size()
                bitmap = page.render(scale=dpi / 72.0)
                pil = bitmap.to_pil().convert("RGB")
                buf = io.BytesIO()
                pil.save(buf, format="PNG", optimize=False)
                lines = _native_lines(page, width_pt, height_pt)
                native = "\n".join(ln.text for ln in lines)
                usable = native_text_usable(native)
                pages.append(
                    PageImage(
                        page_number=idx + 1,
                        width_px=pil.width,
                        height_px=pil.height,
                        dpi=dpi,
                        png_bytes=buf.getvalue(),
                        native_text=native if usable else None,
                        native_lines=tuple(lines) if usable else (),
                    )
                )
            finally:
                page.close()
    finally:
        pdf.close()
    return pages
