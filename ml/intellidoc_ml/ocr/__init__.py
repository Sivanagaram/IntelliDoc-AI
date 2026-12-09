"""OCR: native text layer when usable, otherwise PaddleOCR."""

from __future__ import annotations

from intellidoc_ml.contracts import PageImage, PageOCR
from intellidoc_ml.ocr.layout import make_page


def ocr_page(page: PageImage, lang: str = "en") -> PageOCR:
    if page.native_lines:
        return make_page(page.page_number, page.native_lines, engine="native", language=lang)
    from intellidoc_ml.ocr.paddle_engine import ocr_page as paddle_ocr

    return paddle_ocr(page, lang=lang)
