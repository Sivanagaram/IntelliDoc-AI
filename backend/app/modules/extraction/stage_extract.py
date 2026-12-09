"""Stage 4: extract — extracted_entities + extracted_fields. Manual corrections survive re-runs."""
from __future__ import annotations

from sqlalchemy import text

from app.contracts.pipeline import StageContext, StageResult
from app.core.ml import run_ml
from app.modules.documents import service as docs
from app.modules.extraction import service as ex
from app.modules.extraction.models import ExtractedField
from app.pipeline.model_cache import versions_for


class ExtractStage:
    key = "extract"
    depends_on = ("classify",)

    async def run(self, ctx: StageContext) -> StageResult:
        s = ctx.session
        text_doc = await docs.load_document_text(s, ctx.org_id, ctx.document_id)
        c = await ex.get_classification(s, ctx.org_id, ctx.document_id)
        doc_type = c.doc_type if c else "other"
        pages = await ex.page_map(s, ctx.org_id, ctx.document_id)

        await ctx.progress(10, "entities")
        entities = await run_ml(ctx.ml.extract_entities, text_doc)
        await s.execute(text("DELETE FROM extracted_entities "
                             "WHERE org_id=:o AND document_id=:d AND source <> 'manual'"),
                        {"o": ctx.org_id, "d": ctx.document_id})
        for e in entities:
            s.add(ex.new_entity(ctx.org_id, ctx.document_id, pages.get(e.page_number), e))

        await ctx.progress(55, "fields")
        fields = await run_ml(ctx.ml.extract_fields, doc_type, text_doc, entities)
        manual_keys = set((await s.execute(text(
            "SELECT field_key FROM extracted_fields WHERE org_id=:o AND document_id=:d AND is_manual"),
            {"o": ctx.org_id, "d": ctx.document_id})).scalars())
        await s.execute(text("DELETE FROM extracted_fields WHERE org_id=:o AND document_id=:d AND NOT is_manual"),
                        {"o": ctx.org_id, "d": ctx.document_id})
        written = 0
        seen: set[str] = set()
        for fr in fields:
            if fr.key in manual_keys or fr.key in seen:
                continue
            seen.add(fr.key)
            cols = ex.field_columns(fr.value, fr.value_type)
            s.add(ExtractedField(org_id=ctx.org_id, document_id=ctx.document_id,
                                 page_id=pages.get(fr.page_number) if fr.page_number else None, field_key=fr.key,
                                 bbox=ex.bbox_in(fr.bbox), confidence=ex.clamp_conf(fr.confidence), is_manual=False,
                                 **cols))
            written += 1
        await s.flush()
        pii = sum(1 for e in entities if e.is_pii)
        return StageResult(metrics={"entities": len(entities), "pii_entities": pii, "fields": written,
                                    "manual_fields_kept": len(manual_keys), "doc_type": doc_type},
                           model_versions=versions_for(ctx.ml, "ner"),
                           message=f"{len(entities)} entities, {written} fields")
