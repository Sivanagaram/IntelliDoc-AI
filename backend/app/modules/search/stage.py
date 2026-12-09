"""Stage 5: embed_index — document_chunks + the org's FAISS index (ids from faiss_id_seq)."""
from __future__ import annotations

import numpy as np
from sqlalchemy import text

from app.contracts.pipeline import StageContext, StageResult
from app.core.ml import run_ml
from app.core.schemas import bbox_in
from app.modules.documents import service as docs
from app.modules.search import service as search_service
from app.modules.search.models import DocumentChunk


class EmbedIndexStage:
    key = "embed_index"
    depends_on = ("ocr",)

    async def run(self, ctx: StageContext) -> StageResult:
        s = ctx.session
        org = str(ctx.org_id)
        text_doc = await docs.load_document_text(s, ctx.org_id, ctx.document_id)
        chunks = await run_ml(ctx.ml.chunk, text_doc)
        await ctx.progress(20, f"{len(chunks)} chunks")
        vectors = None
        if chunks:
            vectors = np.asarray(await run_ml(ctx.ml.embed, [c.text for c in chunks]), dtype=np.float32)
        await ctx.progress(70, "indexing")
        # Serialise FAISS writes per org (multiple workers).
        await s.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"faiss:{org}"})
        old_ids = [int(x) for x in (await s.execute(text(
            "SELECT faiss_id FROM document_chunks WHERE org_id=:o AND document_id=:d"),
            {"o": ctx.org_id, "d": ctx.document_id})).scalars()]
        if old_ids:
            await run_ml(ctx.ml.index_remove, org, old_ids)
        await s.execute(text("DELETE FROM document_chunks WHERE org_id=:o AND document_id=:d"),
                        {"o": ctx.org_id, "d": ctx.document_id})
        model_name = str(ctx.ml.embedding_model)
        if chunks and vectors is not None:
            ids = [int(x) for x in (await s.execute(text(
                "SELECT nextval('faiss_id_seq') FROM generate_series(1, :n)"), {"n": len(chunks)})).scalars()]
            await run_ml(ctx.ml.index_add, org, ids, vectors)
            for c, fid in zip(chunks, ids, strict=True):
                s.add(DocumentChunk(org_id=ctx.org_id, document_id=ctx.document_id, page_number=c.page_number,
                                    chunk_index=c.index, text=c.text, token_count=c.token_count,
                                    bbox=bbox_in(c.bbox), faiss_id=fid, embedding_model=model_name))
            search_service.save_doc_vector(ctx.storage, ctx.org_id, ctx.document_id, vectors)
        else:
            search_service.delete_doc_vector(ctx.storage, ctx.org_id, ctx.document_id)
        await s.flush()
        return StageResult(metrics={"chunks": len(chunks), "removed_ids": len(old_ids),
                                    "dim": int(vectors.shape[1]) if vectors is not None and vectors.ndim == 2 else 0},
                           model_versions={"embedding": model_name}, message=f"{len(chunks)} chunks indexed")
