"""Stage 2: ocr — PageOCR per page into document_pages; maintains documents.language + full_text_tsv."""
from __future__ import annotations

import json
from collections import Counter
from typing import Any

from app.contracts.pipeline import StageContext, StageError, StageResult
from app.core.ml import run_ml
from app.modules.documents import service as docs
from app.modules.documents.stage_preprocess import sidecar_key


def rebuild_page_image(storage: Any, storage_key: str, page: Any) -> Any:
    from intellidoc_ml.contracts import OCRLine, PageImage

    native_text, native_lines = None, ()
    key = sidecar_key(storage_key, page.page_number)
    if storage.exists(key):
        side = json.loads(storage.get(key))
        native_text = side.get("native_text")
        native_lines = tuple(OCRLine(text=ln["text"], bbox=tuple(ln["bbox"]), confidence=float(ln["confidence"]))
                             for ln in side.get("native_lines", []))
    return PageImage(page_number=page.page_number, width_px=page.width_px, height_px=page.height_px, dpi=page.dpi,
                     png_bytes=storage.get(page.image_key), native_text=native_text, native_lines=native_lines)


class OCRStage:
    key = "ocr"
    depends_on = ("preprocess",)

    async def run(self, ctx: StageContext) -> StageResult:
        s = ctx.session
        doc = await docs.get_document(s, ctx.org_id, ctx.document_id, include_deleted=True)
        pages = await docs.get_pages(s, ctx.org_id, ctx.document_id)
        if not pages:
            raise StageError("no pages; run preprocess first")
        cached = ctx.scratch.get("page_images", {})
        langs: Counter[str] = Counter()
        engines: Counter[str] = Counter()
        confs: list[float] = []
        for i, page in enumerate(pages, start=1):
            img = cached.get(page.page_number) or rebuild_page_image(ctx.storage, doc.storage_key, page)
            result = await run_ml(ctx.ml.ocr_page, img)
            page.text = result.text
            page.ocr_json = result.to_json()
            conf = max(0.0, min(1.0, float(result.confidence)))
            page.ocr_confidence = round(conf, 3)  # type: ignore[assignment]
            page.ocr_engine = result.engine
            confs.append(conf)
            engines[result.engine] += 1
            if result.language:
                langs[result.language] += len(result.text or "")
            await ctx.progress(int(100 * i / len(pages)) - 1, f"OCR page {i}/{len(pages)}")
        doc.language = langs.most_common(1)[0][0] if langs else doc.language
        await s.flush()
        await docs.refresh_full_text_tsv(s, ctx.org_id, ctx.document_id)
        ctx.scratch.pop("page_images", None)
        avg = sum(confs) / len(confs) if confs else 0.0
        return StageResult(metrics={"pages": len(pages), "avg_confidence": round(avg, 4),
                                    "engines": dict(engines), "language": doc.language},
                           model_versions={"ocr": ",".join(sorted(engines))})
