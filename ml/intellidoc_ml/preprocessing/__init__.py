"""Preprocessing: bytes + mime type -> list[PageImage]."""

from __future__ import annotations

from intellidoc_ml.contracts import PageImage

PDF_MIMES = {"application/pdf", "application/x-pdf"}
IMAGE_MIMES = {"image/png", "image/jpeg", "image/jpg", "image/tiff", "image/tif", "image/bmp", "image/webp"}
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
DOCX_MIMES = {DOCX_MIME, "application/docx"}


def sniff_mime(data: bytes) -> str | None:
    if data[:5] == b"%PDF-":
        return "application/pdf"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        return "image/tiff"
    if data[:2] == b"PK" and b"word/" in data[:4000]:
        return DOCX_MIME
    return None


def preprocess(data: bytes, mime_type: str, dpi: int = 200) -> list[PageImage]:
    if not data:
        raise ValueError("empty document")
    mime = (mime_type or "").split(";")[0].strip().lower()
    if mime not in PDF_MIMES | IMAGE_MIMES | DOCX_MIMES:
        mime = sniff_mime(data) or mime
    if mime in PDF_MIMES:
        from intellidoc_ml.preprocessing.pdf_raster import pdf_to_pages

        return pdf_to_pages(data, dpi=dpi)
    if mime in IMAGE_MIMES:
        from intellidoc_ml.preprocessing.image_ops import images_to_pages

        return images_to_pages(data, dpi=dpi)
    if mime in DOCX_MIMES:
        from intellidoc_ml.preprocessing.docx_render import docx_to_pages

        return docx_to_pages(data)
    raise ValueError(f"unsupported mime type: {mime_type!r}")
