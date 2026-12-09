"""Stage 3: classify — document_classifications (history kept) + documents.doc_type."""
from __future__ import annotations

from app.contracts.enums import DocType
from app.contracts.pipeline import StageContext, StageError, StageResult
from app.core.ml import run_ml
from app.modules.documents import service as docs
from app.modules.extraction import service as ex


class ClassifyStage:
    key = "classify"
    depends_on = ("ocr",)

    async def run(self, ctx: StageContext) -> StageResult:
        s = ctx.session
        current = await ex.get_classification(s, ctx.org_id, ctx.document_id)
        if current is not None and current.is_manual:
            # A reviewer's manual class wins over the model on re-runs.
            await docs.set_denormalised(s, ctx.org_id, ctx.document_id, doc_type=current.doc_type)
            return StageResult(metrics={"skipped": "manual_classification"}, message="kept manual classification",
                               model_versions={"classifier": "manual"})
        text = await docs.load_document_text(s, ctx.org_id, ctx.document_id)
        if not text.pages:
            raise StageError("no OCR text; run ocr first")
        res = await run_ml(ctx.ml.classify, text)
        doc_type = res.doc_type if res.doc_type in DocType.__members__ else "other"
        await ex.save_classification(s, ctx.org_id, ctx.document_id, doc_type=doc_type, confidence=res.confidence,
                                     probabilities=dict(res.probabilities), model_name=res.model_name,
                                     model_version=res.model_version, is_manual=False)
        await docs.set_denormalised(s, ctx.org_id, ctx.document_id, doc_type=doc_type)
        return StageResult(metrics={"doc_type": doc_type, "confidence": round(float(res.confidence), 4)},
                           model_versions={res.model_name: res.model_version}, message=f"{doc_type}")
