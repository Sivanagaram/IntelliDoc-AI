"""Stage 1: preprocess — rasterise pages, store PNGs + native-text sidecars, write document_pages."""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text

from app.contracts.pipeline import StageContext, StageError, StageResult
from app.core.config import get_settings
from app.core.ml import run_ml
from app.modules.documents import service as docs
from app.modules.documents.models import DocumentPage


def page_base(storage_key: str) -> str:
    return storage_key.rsplit("/", 1)[0]


def sidecar_key(storage_key: str, n: int) -> str:
    return f"{page_base(storage_key)}/pages/{n}.native.json"


class PreprocessStage:
    key = "preprocess"
    depends_on: tuple[str, ...] = ()

    async def run(self, ctx: StageContext) -> StageResult:
        s = ctx.session
        doc = await docs.get_document(s, ctx.org_id, ctx.document_id, include_deleted=True)
        data = ctx.storage.get(doc.storage_key)
        await ctx.progress(5, "rasterising")
        pages: list[Any] = await run_ml(ctx.ml.preprocess, data, doc.mime_type)
        if not pages:
            raise StageError("document has no pages")
        max_pages = get_settings().max_pages
        if len(pages) > max_pages:
            raise StageError(f"document has {len(pages)} pages (limit {max_pages})")
        await s.execute(text("DELETE FROM document_pages WHERE document_id = :d AND org_id = :o"),
                        {"d": doc.id, "o": ctx.org_id})
        base = page_base(doc.storage_key)
        native_pages = 0
        for i, p in enumerate(pages, start=1):
            image_key = f"{base}/pages/{p.page_number}.png"
            ctx.storage.put(image_key, p.png_bytes)
            has_text = bool(p.native_text and p.native_text.strip())
            native_pages += int(has_text)
            ctx.storage.put(sidecar_key(doc.storage_key, p.page_number), json.dumps({
                "native_text": p.native_text,
                "native_lines": [{"text": ln.text, "bbox": list(ln.bbox), "confidence": ln.confidence}
                                 for ln in (p.native_lines or ())],
            }).encode())
            s.add(DocumentPage(org_id=ctx.org_id, document_id=doc.id, page_number=p.page_number,
                               width_px=p.width_px, height_px=p.height_px, dpi=p.dpi, image_key=image_key,
                               has_text_layer=has_text))
            await ctx.progress(5 + int(90 * i / len(pages)), f"page {i}/{len(pages)}")
        doc.page_count = len(pages)
        ctx.scratch["page_images"] = {p.page_number: p for p in pages}
        return StageResult(metrics={"pages": len(pages), "native_text_pages": native_pages},
                           message=f"{len(pages)} page(s)")
