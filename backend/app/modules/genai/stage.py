"""Stage 7: summarize — document_summaries (kind=executive). Failure here never fails the document."""
from __future__ import annotations

from app.contracts.pipeline import StageContext, StageResult
from app.modules.genai import service


class SummarizeStage:
    key = "summarize"
    depends_on = ("risk",)

    async def run(self, ctx: StageContext) -> StageResult:
        row = await service.generate_summary(ctx.session, ctx.ml, ctx.org_id, ctx.document_id, "executive",
                                             ctx.org_settings)
        return StageResult(metrics={"provider": row.provider, "chars": len(row.content),
                                    "key_points": len(row.key_points or [])},
                           model_versions={"llm": f"{row.provider}:{row.model}", "prompt": row.prompt_version},
                           message=f"summary via {row.provider}")
