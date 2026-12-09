from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.enums import DocType, FindingSource, FindingStatus, RiskLevel
from app.core.db import get_session
from app.core.errors import NotFound
from app.core.events import Event, publish
from app.core.ml import get_ml, run_ml
from app.core.pagination import Page, paginate
from app.core.schemas import Schema
from app.core.security import CurrentUser, require_role, utcnow
from app.modules.audit import service as audit
from app.modules.documents import service as docs
from app.modules.documents.models import Document
from app.modules.review import service as review
from app.modules.risk import service
from app.modules.risk.models import RiskAssessment, RiskFinding
from app.modules.users import service as users_service

router = APIRouter(tags=["risk"])


class Evidence(Schema):
    text: str
    page_number: int | None
    bbox: list[float] | None
    field_key: str | None = None
    related_document_id: str | None = None


class FindingOut(Schema):
    id: UUID
    source: FindingSource
    code: str
    title: str
    category: str | None
    severity: RiskLevel
    score_contribution: float
    evidence: list[Evidence]
    explanation: str | None
    status: FindingStatus
    status_note: str | None
    status_by: UUID | None
    status_at: datetime | None


class FindingDocument(Schema):
    id: UUID
    filename: str
    doc_type: DocType | None
    risk_level: RiskLevel | None


class FindingWithDoc(FindingOut):
    document_id: UUID
    document: FindingDocument
    created_at: datetime


class ComponentScores(Schema):
    rules: float = 0.0
    anomaly: float = 0.0
    text_model: float = 0.0


class RiskAssessmentOut(Schema):
    id: UUID
    score: float
    level: RiskLevel
    component_scores: ComponentScores
    findings: list[FindingOut]
    model_versions: dict[str, str]
    created_at: datetime


class FindingPatch(Schema):
    status: Literal["confirmed", "dismissed"]
    note: str | None = Field(None, max_length=2000)


class RiskRuleOut(Schema):
    id: UUID
    org_id: UUID | None
    code: str
    name: str
    description: str | None
    category: str
    applies_to: list[DocType]
    severity: RiskLevel
    weight: float
    definition: dict[str, Any]
    is_enabled: bool


class RiskRuleCreate(Schema):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[A-Z0-9_]+$")
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    category: Literal["fraud", "compliance", "financial", "pii", "contractual", "quality"]
    applies_to: list[DocType] = Field(default_factory=list)
    severity: RiskLevel
    weight: float = Field(1.0, ge=0, le=99)
    definition: dict[str, Any]
    is_enabled: bool = True


class RiskRulePatch(Schema):
    code: str | None = Field(None, min_length=2, max_length=64, pattern=r"^[A-Z0-9_]+$")
    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = None
    category: Literal["fraud", "compliance", "financial", "pii", "contractual", "quality"] | None = None
    applies_to: list[DocType] | None = None
    severity: RiskLevel | None = None
    weight: float | None = Field(None, ge=0, le=99)
    definition: dict[str, Any] | None = None
    is_enabled: bool | None = None


class ValidateIn(Schema):
    definition: dict[str, Any]


class ValidateOut(Schema):
    valid: bool
    errors: list[str]


class RuleTestIn(Schema):
    document_id: UUID


class RuleTestOut(Schema):
    matched: bool
    evidence: list[Evidence]


def _rule_data(body: RiskRuleCreate | RiskRulePatch, exclude_unset: bool) -> dict[str, Any]:
    data = body.model_dump(exclude_unset=exclude_unset)
    if data.get("applies_to") is not None:
        data["applies_to"] = [d.value if hasattr(d, "value") else d for d in data["applies_to"]]
    if data.get("severity") is not None:
        data["severity"] = getattr(data["severity"], "value", data["severity"])
    if data.get("weight") is not None:
        data["weight"] = Decimal(str(data["weight"]))
    return {k: v for k, v in data.items() if not (exclude_unset and v is None and k != "description")}


@router.get("/documents/{document_id}/risk", response_model=RiskAssessmentOut)
async def get_document_risk(document_id: UUID, user: CurrentUser = Depends(require_role("viewer")),
                            s: AsyncSession = Depends(get_session)) -> RiskAssessmentOut:
    await docs.get_document(s, user.org_id, document_id)
    a = await service.current_assessment(s, user.org_id, document_id)
    if a is None:
        raise NotFound("Document has no risk assessment yet", code="RISK_ASSESSMENT_NOT_FOUND")
    findings = await service.findings_for(s, user.org_id, a.id)
    return RiskAssessmentOut(id=a.id, score=float(a.score), level=a.level,
                             component_scores=ComponentScores(**{k: v for k, v in (a.component_scores or {}).items()
                                                                 if k in ("rules", "anomaly", "text_model")}),
                             findings=[FindingOut(**service.finding_out(fd)) for fd in findings],
                             model_versions=a.model_versions or {}, created_at=a.created_at)


@router.get("/risk/findings", response_model=Page[FindingWithDoc])
async def list_findings(status: str | None = None, severity: str | None = None, category: str | None = None,
                        doc_type: str | None = None, document_id: UUID | None = None, limit: int = 25,
                        cursor: str | None = None, user: CurrentUser = Depends(require_role("viewer")),
                        s: AsyncSession = Depends(get_session)) -> Page[FindingWithDoc]:
    stmt = (select(RiskFinding, Document.filename, Document.doc_type, Document.risk_level)
            .join(RiskAssessment, (RiskAssessment.id == RiskFinding.assessment_id) & RiskAssessment.is_current)
            .join(Document, Document.id == RiskFinding.document_id)
            .where(RiskFinding.org_id == user.org_id, Document.org_id == user.org_id, Document.deleted_at.is_(None)))
    if status:
        stmt = stmt.where(RiskFinding.status.in_(status.split(",")))
    if severity:
        stmt = stmt.where(RiskFinding.severity.in_(severity.split(",")))
    if category:
        stmt = stmt.where(RiskFinding.category.in_(category.split(",")))
    if doc_type:
        stmt = stmt.where(Document.doc_type.in_(doc_type.split(",")))
    if document_id:
        stmt = stmt.where(RiskFinding.document_id == document_id)
    from sqlalchemy import literal_column
    from sqlalchemy.sql.elements import ColumnClause

    sev_order: ColumnClause[Any] = literal_column(
        "array_position(ARRAY['critical','high','medium','low'], risk_findings.severity::text)")
    stmt = stmt.order_by(sev_order, RiskFinding.created_at.desc(), RiskFinding.id)
    rows, nxt, total = await paginate(s, stmt, limit=limit, cursor=cursor, sort="findings")
    items = [FindingWithDoc(**service.finding_out(fd), document_id=fd.document_id, created_at=fd.created_at,
                            document=FindingDocument(id=fd.document_id, filename=fn, doc_type=dt, risk_level=rl))
             for fd, fn, dt, rl in rows]
    return Page[FindingWithDoc](items=items, next_cursor=nxt, total=total)


@router.patch("/risk/findings/{finding_id}", response_model=FindingOut)
async def patch_finding(finding_id: UUID, body: FindingPatch, user: CurrentUser = Depends(require_role("reviewer")),
                        s: AsyncSession = Depends(get_session)) -> FindingOut:
    fd = await service.get_finding(s, user.org_id, finding_id)
    old = {"status": fd.status, "note": fd.status_note}
    fd.status = body.status
    fd.status_note = body.note
    fd.status_by = user.id
    fd.status_at = utcnow()
    await review.record(s, user.org_id, fd.document_id, "risk_finding", fd.id, old,
                        {"status": body.status, "note": body.note, "code": fd.code}, user.id)
    await s.commit()
    await publish(Event("risk.finding_status_changed", str(user.org_id),
                        {"finding_id": str(fd.id), "status": body.status, "note": body.note,
                         "actor_id": str(user.id)}))
    return FindingOut(**service.finding_out(fd))


@router.get("/risk/rules", response_model=list[RiskRuleOut])
async def list_rules(category: str | None = None, enabled: bool | None = None,
                     user: CurrentUser = Depends(require_role("analyst")),
                     s: AsyncSession = Depends(get_session)) -> list[RiskRuleOut]:
    rules = await service.effective_rules(s, user.org_id)
    out = [RiskRuleOut(**service.rule_out(r)) for r in rules
           if (category is None or r.category == category) and (enabled is None or r.is_enabled == enabled)]
    return out


@router.post("/risk/rules", response_model=RiskRuleOut, status_code=201)
async def create_rule(body: RiskRuleCreate, user: CurrentUser = Depends(require_role("admin")),
                      s: AsyncSession = Depends(get_session)) -> RiskRuleOut:
    r = await service.create_rule(s, get_ml(), user.org_id, _rule_data(body, exclude_unset=False))
    await audit.log(s, user.org_id, "risk.rule.create", actor_id=user.id, target_type="risk_rule", target_id=r.id,
                    metadata={"code": r.code})
    await s.commit()
    return RiskRuleOut(**service.rule_out(r))


@router.post("/risk/rules/validate", response_model=ValidateOut)
async def validate_rule(body: ValidateIn, user: CurrentUser = Depends(require_role("admin"))) -> ValidateOut:
    errors = await run_ml(service.validate_definition, get_ml(), body.definition)
    return ValidateOut(valid=not errors, errors=errors)


@router.patch("/risk/rules/{rule_id}", response_model=RiskRuleOut)
async def patch_rule(rule_id: UUID, body: RiskRulePatch, user: CurrentUser = Depends(require_role("admin")),
                     s: AsyncSession = Depends(get_session)) -> RiskRuleOut:
    changes = _rule_data(body, exclude_unset=True)
    r = await service.patch_rule(s, get_ml(), user.org_id, rule_id, changes)
    await audit.log(s, user.org_id, "risk.rule.update", actor_id=user.id, target_type="risk_rule", target_id=r.id,
                    metadata={"code": r.code, "fields": sorted(changes)})
    await s.commit()
    return RiskRuleOut(**service.rule_out(r))


@router.post("/risk/rules/{rule_id}/test", response_model=RuleTestOut)
async def test_rule(rule_id: UUID, body: RuleTestIn, user: CurrentUser = Depends(require_role("admin")),
                    s: AsyncSession = Depends(get_session)) -> RuleTestOut:
    rule = await service.get_rule_visible(s, user.org_id, rule_id)
    await docs.get_document(s, user.org_id, body.document_id)
    settings = await users_service.get_org_settings(s, user.org_id)
    ctx, _ = await service.build_context(s, user.org_id, body.document_id, settings)
    rd = service.rule_out(rule)
    rd["is_enabled"] = True
    result = await run_ml(get_ml().assess_risk, ctx, [rd])
    matched = [fd for fd in result.findings if fd.code == rule.code]
    evidence = [Evidence(**e) for fd in matched for e in service._evidence(fd.evidence)]
    return RuleTestOut(matched=bool(matched), evidence=evidence)
