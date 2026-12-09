"""Risk rules (global defaults + org overrides), assessments and findings."""
from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.enums import DocType, FindingSource, RiskLevel
from app.core.errors import AppError, Conflict, NotFound
from app.core.ml import run_ml
from app.core.repository import TenantScopedRepository
from app.core.schemas import f
from app.core.security import utcnow
from app.modules.documents import service as docs
from app.modules.extraction import service as ex
from app.modules.risk.history import SqlHistoryLookup
from app.modules.risk.models import RiskAssessment, RiskFinding, RiskRule

log = structlog.get_logger("risk")


class AssessmentRepo(TenantScopedRepository[RiskAssessment]):
    model = RiskAssessment


class FindingRepo(TenantScopedRepository[RiskFinding]):
    model = RiskFinding


def clamp_score(v: float | None) -> Decimal:
    return Decimal(str(round(max(0.0, min(100.0, float(v or 0.0))), 2)))


def valid_doc_types(values: Any) -> list[str]:
    return [str(v) for v in (values or []) if str(v) in DocType.__members__]


# --------------------------------------------------------------------------- rules
def rule_out(r: RiskRule) -> dict[str, Any]:
    return {"id": r.id, "org_id": r.org_id, "code": r.code, "name": r.name, "description": r.description,
            "category": r.category, "applies_to": list(r.applies_to or []), "severity": r.severity,
            "weight": float(r.weight), "definition": r.definition, "is_enabled": r.is_enabled}


async def seed_default_rules(s: AsyncSession, defaults: list[dict[str, Any]]) -> int:
    added = 0
    for d in defaults:
        sev = str(d.get("severity", "medium"))
        res = await s.execute(text("""
            INSERT INTO risk_rules (org_id, code, name, description, category, applies_to, severity, weight, definition)
            VALUES (NULL, :code, :name, :desc, :cat, CAST(:applies AS doc_type[]), CAST(:sev AS risk_level), :w,
                    CAST(:defn AS jsonb))
            ON CONFLICT (org_id, code) DO NOTHING RETURNING id"""), {
            "code": d["code"], "name": d.get("name") or d["code"], "desc": d.get("description"),
            "cat": d.get("category", "compliance"), "applies": valid_doc_types(d.get("applies_to")),
            "sev": sev if sev in RiskLevel.__members__ else "medium", "w": float(d.get("weight", 1.0)),
            "defn": __import__("json").dumps(d.get("definition") or {})})
        added += len(res.all())
    await s.commit()
    return added


async def effective_rules(s: AsyncSession, org_id: UUID) -> list[RiskRule]:
    """Org rules + global rules not overridden by an org rule with the same code."""
    rows = list((await s.execute(select(RiskRule).where((RiskRule.org_id == org_id) | (RiskRule.org_id.is_(None)))
                                 .order_by(RiskRule.code))).scalars())
    org_codes = {r.code for r in rows if r.org_id is not None}
    return [r for r in rows if r.org_id is not None or r.code not in org_codes]


def rules_for_doc(rules: list[RiskRule], doc_type: str) -> list[dict[str, Any]]:
    return [rule_out(r) for r in rules if r.is_enabled and (not r.applies_to or doc_type in r.applies_to)]


async def get_rule_visible(s: AsyncSession, org_id: UUID, rule_id: UUID) -> RiskRule:
    r = (await s.execute(select(RiskRule).where(RiskRule.id == rule_id,
                                                (RiskRule.org_id == org_id) | (RiskRule.org_id.is_(None)))))\
        .scalar_one_or_none()
    if r is None:
        raise NotFound("Rule not found", code="RISK_RULE_NOT_FOUND")
    return r


def validate_definition(ml: Any, definition: dict[str, Any]) -> list[str]:
    if not isinstance(definition, dict) or not definition:
        return ["definition must be a non-empty object"]
    try:
        return [str(e) for e in ml.validate_rule(definition)]
    except Exception as exc:  # noqa: BLE001
        return [f"validator error: {exc}"]


async def create_rule(s: AsyncSession, ml: Any, org_id: UUID, data: dict[str, Any]) -> RiskRule:
    errors = await run_ml(validate_definition, ml, data["definition"])
    if errors:
        raise AppError("Invalid rule definition", code="RISK_RULE_INVALID", status_code=422,
                       details={"errors": errors})
    exists = (await s.execute(select(RiskRule.id).where(RiskRule.org_id == org_id, RiskRule.code == data["code"])))\
        .scalar_one_or_none()
    if exists:
        raise Conflict("A rule with this code already exists in your organization", code="RISK_RULE_CODE_TAKEN")
    r = RiskRule(org_id=org_id, **data)
    s.add(r)
    await s.commit()
    await s.refresh(r)
    return r


async def patch_rule(s: AsyncSession, ml: Any, org_id: UUID, rule_id: UUID, changes: dict[str, Any]) -> RiskRule:
    r = await get_rule_visible(s, org_id, rule_id)
    if "definition" in changes:
        errors = await run_ml(validate_definition, ml, changes["definition"])
        if errors:
            raise AppError("Invalid rule definition", code="RISK_RULE_INVALID", status_code=422,
                           details={"errors": errors})
    if "code" in changes and changes["code"] != r.code:
        clash = (await s.execute(select(RiskRule.id).where(RiskRule.org_id == org_id,
                                                           RiskRule.code == changes["code"]))).scalar_one_or_none()
        if clash:
            raise Conflict("A rule with this code already exists", code="RISK_RULE_CODE_TAKEN")
    if r.org_id is None:
        # copy-on-write: editing a global default creates (or updates) the org override
        override = (await s.execute(select(RiskRule).where(RiskRule.org_id == org_id,
                                                           RiskRule.code == changes.get("code", r.code))))\
            .scalar_one_or_none()
        if override is None:
            base = {k: v for k, v in rule_out(r).items() if k not in ("id", "org_id")}
            base["weight"] = Decimal(str(base["weight"]))
            override = RiskRule(org_id=org_id, **base)
            s.add(override)
        r = override
    for k, v in changes.items():
        setattr(r, k, v)
    r.updated_at = utcnow()
    await s.commit()
    await s.refresh(r)
    return r


# --------------------------------------------------------------------------- context + assessment
async def build_context(s: AsyncSession, org_id: UUID, document_id: UUID, org_settings: dict[str, Any]) -> Any:
    from intellidoc_ml.contracts import RiskContext

    doc = await docs.get_document(s, org_id, document_id, include_deleted=True)
    doc_type = doc.doc_type or "other"
    text_doc = await docs.load_document_text(s, org_id, document_id)
    fields = await ex.ml_fields(s, org_id, document_id, doc_type)
    entities = tuple(await ex.ml_entities(s, org_id, document_id))
    history = SqlHistoryLookup(asyncio.get_running_loop(), org_id, document_id, doc_type)
    return RiskContext(doc_type=doc_type, text=text_doc, fields=fields, entities=entities, history=history,
                       org_settings=dict(org_settings)), history


def finding_out(fd: RiskFinding) -> dict[str, Any]:
    return {"id": fd.id, "source": fd.source, "code": fd.code, "title": fd.title, "category": fd.category,
            "severity": fd.severity, "score_contribution": f(fd.score_contribution), "evidence": fd.evidence or [],
            "explanation": fd.explanation, "status": fd.status, "status_note": fd.status_note,
            "status_by": fd.status_by, "status_at": fd.status_at}


def _evidence(ev: Any) -> list[dict[str, Any]]:
    out = []
    for e in ev or ():
        if isinstance(e, dict):
            item = {"text": str(e.get("text", ""))[:2000], "page_number": e.get("page_number"),
                    "bbox": list(e["bbox"]) if e.get("bbox") else None}
            for k in ("field_key", "related_document_id"):
                if e.get(k) is not None:
                    item[k] = str(e[k])
            out.append(item)
    return out


def clean_features(raw: Any) -> dict[str, Any] | None:
    """JSON-safe copy of an anomaly feature row (drops NaN/inf, non-scalars)."""
    import math

    if not isinstance(raw, dict) or not raw:
        return None
    out: dict[str, Any] = {}
    for k, v in raw.items():
        if isinstance(v, bool) or v is None or isinstance(v, str):
            out[str(k)] = v
        elif isinstance(v, (int, float)) or hasattr(v, "__float__"):
            fv = float(v)
            if math.isfinite(fv):
                out[str(k)] = fv
    return out or None


async def save_assessment(s: AsyncSession, org_id: UUID, document_id: UUID, result: Any,
                          rules_by_code: dict[str, RiskRule], features: dict[str, Any] | None = None) -> RiskAssessment:
    prev = (await s.execute(select(RiskFinding).join(RiskAssessment, RiskAssessment.id == RiskFinding.assessment_id)
                            .where(RiskAssessment.org_id == org_id, RiskAssessment.document_id == document_id,
                                   RiskAssessment.is_current))).scalars().all()
    prev_status = {p.code: p for p in prev if p.status != "open"}
    await s.execute(update(RiskAssessment).where(RiskAssessment.org_id == org_id,
                                                 RiskAssessment.document_id == document_id,
                                                 RiskAssessment.is_current).values(is_current=False))
    await s.flush()
    level = result.level if result.level in RiskLevel.__members__ else "low"
    a = RiskAssessment(org_id=org_id, document_id=document_id, score=clamp_score(result.score), level=level,
                       component_scores={k: float(v) for k, v in (result.component_scores or {}).items()},
                       model_versions={k: str(v) for k, v in (result.model_versions or {}).items()},
                       features=clean_features(features), is_current=True)
    AssessmentRepo(s, org_id).add(a)
    await s.flush()
    for fdg in result.findings:
        rule = rules_by_code.get(fdg.code)
        src = fdg.source if fdg.source in FindingSource.__members__ else "rule"
        sev = fdg.severity if fdg.severity in RiskLevel.__members__ else "medium"
        carried = prev_status.get(fdg.code)
        s.add(RiskFinding(org_id=org_id, assessment_id=a.id, document_id=document_id,
                          rule_id=rule.id if rule and src == "rule" else None, source=src, code=fdg.code,
                          title=fdg.title, category=fdg.category or (rule.category if rule else None), severity=sev,
                          score_contribution=clamp_score(fdg.score), evidence=_evidence(fdg.evidence),
                          explanation=fdg.explanation,
                          status=carried.status if carried else "open",
                          status_by=carried.status_by if carried else None,
                          status_note=carried.status_note if carried else None,
                          status_at=carried.status_at if carried else None))
    await s.flush()
    await docs.set_denormalised(s, org_id, document_id, risk_score=a.score, risk_level=level)
    return a


async def current_assessment(s: AsyncSession, org_id: UUID, document_id: UUID) -> RiskAssessment | None:
    return (await s.execute(AssessmentRepo(s, org_id).select().where(
        RiskAssessment.document_id == document_id, RiskAssessment.is_current))).scalar_one_or_none()


async def findings_for(s: AsyncSession, org_id: UUID, assessment_id: UUID) -> list[RiskFinding]:
    return list((await s.execute(FindingRepo(s, org_id).select().where(RiskFinding.assessment_id == assessment_id)
                                 .order_by(RiskFinding.score_contribution.desc(), RiskFinding.code))).scalars())


async def get_finding(s: AsyncSession, org_id: UUID, finding_id: UUID) -> RiskFinding:
    fd = await FindingRepo(s, org_id).get(finding_id)
    if fd is None:
        raise NotFound("Finding not found", code="RISK_FINDING_NOT_FOUND")
    return fd
