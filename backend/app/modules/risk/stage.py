"""Stage 6: risk — risk_assessments + risk_findings; documents.risk_score / risk_level."""
from __future__ import annotations

import structlog

from app.contracts.pipeline import StageContext, StageResult
from app.core.ml import run_ml
from app.modules.risk import service

log = structlog.get_logger("risk.stage")


class RiskStage:
    key = "risk"
    depends_on = ("extract", "embed_index")

    async def run(self, ctx: StageContext) -> StageResult:
        s = ctx.session
        risk_ctx, history = await service.build_context(s, ctx.org_id, ctx.document_id, ctx.org_settings)
        all_rules = await service.effective_rules(s, ctx.org_id)
        rules = service.rules_for_doc(all_rules, risk_ctx.doc_type)
        await ctx.progress(20, f"{len(rules)} rules")
        result = await run_ml(ctx.ml.assess_risk, risk_ctx, rules)
        await ctx.progress(80, "features")
        features = None
        feat_fn = getattr(ctx.ml, "risk_features", None)  # optional helper outside the MLService Protocol
        if callable(feat_fn):
            try:
                features = await run_ml(feat_fn, risk_ctx)
            except Exception as exc:  # noqa: BLE001
                log.warning("risk_features_failed", error=str(exc))
        a = await service.save_assessment(s, ctx.org_id, ctx.document_id, result, {r.code: r for r in all_rules},
                                          features=features)
        return StageResult(metrics={"score": float(a.score), "level": a.level, "findings": len(result.findings),
                                    "rules_evaluated": len(rules), "history_calls": history.calls,
                                    "features_stored": a.features is not None,
                                    "fields": len(risk_ctx.fields), "entities": len(risk_ctx.entities)},
                           model_versions={k: str(v) for k, v in (result.model_versions or {}).items()},
                           message=f"{a.level} ({float(a.score):.0f})")
