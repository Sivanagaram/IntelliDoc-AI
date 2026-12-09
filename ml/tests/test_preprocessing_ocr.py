from __future__ import annotations

import io
from typing import Any

import numpy as np
import pytest
from PIL import Image

from intellidoc_ml.contracts import OCRLine
from intellidoc_ml.ocr.layout import build_rows, make_page
from intellidoc_ml.preprocessing import preprocess, sniff_mime
from intellidoc_ml.preprocessing.image_ops import estimate_skew, rotate
from intellidoc_ml.preprocessing.pdf_raster import native_text_usable
from intellidoc_ml.utils.spans import line_spans, locate_in_page
from tests.conftest import MIMES, SAMPLES


def test_pdf_native_text_and_bboxes(svc: Any) -> None:
    pages = svc.preprocess((SAMPLES / "01_invoice_clean.pdf").read_bytes(), "application/pdf")
    assert len(pages) == 1
    p = pages[0]
    assert p.png_bytes[:8] == b"\x89PNG\r\n\x1a\n" and p.dpi == 200 and p.width_px == 1700
    assert p.native_text and "INV-2026-0042" in p.native_text
    assert all(0 <= v <= 1 for ln in p.native_lines for v in ln.bbox)


def test_docx_renders_page_with_native_lines(svc: Any) -> None:
    pages = svc.preprocess((SAMPLES / "08_letter.docx").read_bytes(), MIMES[".docx"])
    assert pages and pages[0].native_lines
    assert "Natarajan" in (pages[0].native_text or "")
    assert Image.open(io.BytesIO(pages[0].png_bytes)).size == (1700, 2200)


def test_multipage_tiff() -> None:
    frames = [Image.new("RGB", (400, 300), "white") for _ in range(3)]
    buf = io.BytesIO()
    frames[0].save(buf, format="TIFF", save_all=True, append_images=frames[1:])
    pages = preprocess(buf.getvalue(), "image/tiff")
    assert [p.page_number for p in pages] == [1, 2, 3]
    assert all(p.native_text is None for p in pages)


def test_sniff_and_errors() -> None:
    assert sniff_mime(b"%PDF-1.7") == "application/pdf"
    with pytest.raises(ValueError):
        preprocess(b"hello", "text/plain")
    assert not native_text_usable("short")
    assert native_text_usable("This is a perfectly normal line of native PDF text with enough characters.")


def test_deskew_estimates_rotation() -> None:
    import cv2

    img = np.full((800, 1200), 255, np.uint8)
    for i in range(12):
        cv2.putText(img, "THE QUICK BROWN FOX JUMPS 12345", (60, 80 + i * 55), cv2.FONT_HERSHEY_SIMPLEX, 1.2, 0, 2)
    rotated = rotate(img, 3.0)
    assert abs(abs(estimate_skew(rotated)) - 3.0) < 1.0
    assert abs(estimate_skew(img)) < 0.5


def test_layout_rows_blocks_and_spans() -> None:
    lines = [
        OCRLine("Total:", (0.6, 0.50, 0.7, 0.52), 0.9),
        OCRLine("Invoice", (0.1, 0.10, 0.3, 0.13), 0.99),
        OCRLine("$12.00", (0.8, 0.505, 0.9, 0.52), 0.8),
        OCRLine("Acme Ltd", (0.1, 0.14, 0.3, 0.16), 0.95),
    ]
    rows = build_rows(lines)
    assert [[c.text for c in r] for r in rows] == [["Invoice"], ["Acme Ltd"], ["Total:", "$12.00"]]
    page = make_page(1, lines, engine="native", language="en")
    assert "Total:  $12.00" in page.text
    assert 0.8 < page.confidence < 1.0
    spans = line_spans(page)
    s = page.text.index("$12.00")
    bb = locate_in_page(spans, s, s + 6)
    assert bb is not None and bb[0] == pytest.approx(0.8, abs=1e-3)


@pytest.mark.parametrize("name", ["07_invoice_scanned.jpg"])
def test_paddleocr_on_scanned_invoice(docs: dict[str, Any], name: str) -> None:
    page = docs[name].pages[0]
    assert page.engine.startswith("paddleocr")
    assert page.confidence > 0.85
    for token in ("BB-55107", "1,365.32", "Bluebird", "PO-78004"):
        assert token in page.text
    assert {b.type for b in page.blocks} & {"table", "text"}


def test_native_engine_used_for_text_pdfs(docs: dict[str, Any]) -> None:
    assert docs["01_invoice_clean.pdf"].pages[0].engine == "native"
    assert docs["08_letter.docx"].pages[0].engine == "native"
