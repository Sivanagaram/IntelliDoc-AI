"""ExtractionReader + writes for classification / entities / fields."""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.enums import DocType
from app.core.config import get_settings
from app.core.ml import MLNotAvailable, get_ml
from app.core.repository import TenantScopedRepository
from app.core.schemas import bbox_in, bbox_out, f
from app.modules.documents.models import DocumentPage
from app.modules.extraction.models import DocumentClassification, ExtractedEntity, ExtractedField


class ClassificationRepo(TenantScopedRepository[DocumentClassification]):
    model = DocumentClassification


class EntityRepo(TenantScopedRepository[ExtractedEntity]):
    model = ExtractedEntity


class FieldRepo(TenantScopedRepository[ExtractedField]):
    model = ExtractedField


def clamp_conf(v: float | None) -> Decimal:
    x = max(0.0, min(1.0, float(v or 0.0)))
    return Decimal(str(round(x, 3)))


# --------------------------------------------------------------------------- schemas
_schema_cache: dict[str, list[dict[str, Any]]] | None = None


def field_schemas() -> dict[str, list[dict[str, Any]]]:
    """{doc_type: [{key,label,type,required}]} from the ML layer (cached). Empty if ML unavailable."""
    global _schema_cache
    if _schema_cache is None:
        try:
            raw = get_ml().field_schemas()
        except MLNotAvailable:
            return {}
        _schema_cache = {dt: [{"key": fs.key, "label": fs.label, "type": fs.type, "required": bool(fs.required)}
                              for fs in items] for dt, items in raw.items()}
    return _schema_cache


def reset_schema_cache() -> None:
    global _schema_cache
    _schema_cache = None


def schema_for(doc_type: str | None) -> list[dict[str, Any]]:
    return field_schemas().get(doc_type or "", []) if doc_type else []


# --------------------------------------------------------------------------- value conversion
def field_columns(value: Any, value_type: str) -> dict[str, Any]:
    cols: dict[str, Any] = {"value_text": None, "value_number": None, "value_date": None,
                            "value_json": {"value": value, "value_type": value_type}}
    if value is None:
        return cols
    if value_type in ("number", "money"):
        try:
            num = Decimal(str(value).replace(",", "").strip())
            if abs(num) < Decimal("1e14"):
                cols["value_number"] = num.quantize(Decimal("0.0001"))
        except (InvalidOperation, ValueError):
            pass
        cols["value_text"] = str(value)
    elif value_type == "date":
        try:
            cols["value_date"] = date.fromisoformat(str(value)[:10])
        except ValueError:
            pass
        cols["value_text"] = str(value)
    elif value_type == "line_items":
        pass
    else:
        cols["value_text"] = str(value)
    return cols


def field_value(fld: ExtractedField) -> Any:
    vj = fld.value_json
    if isinstance(vj, dict) and "value" in vj:
        return vj["value"]
    if fld.value_number is not None:
        return float(fld.value_number)
    if fld.value_date is not None:
        return fld.value_date.isoformat()
    return vj if vj is not None else fld.value_text


def field_type(fld: ExtractedField, schema: list[dict[str, Any]] | None = None) -> str:
    vj = fld.value_json
    if isinstance(vj, dict) and vj.get("value_type"):
        return str(vj["value_type"])
    for sc in schema or []:
        if sc["key"] == fld.field_key:
            return str(sc["type"])
    return "string"


# --------------------------------------------------------------------------- reads
async def page_map(s: AsyncSession, org_id: UUID, document_id: UUID) -> dict[int, UUID]:
    rows = (await s.execute(select(DocumentPage.page_number, DocumentPage.id).where(
        DocumentPage.org_id == org_id, DocumentPage.document_id == document_id))).all()
    return {n: pid for n, pid in rows}


async def get_classification(s: AsyncSession, org_id: UUID, document_id: UUID) -> DocumentClassification | None:
    repo = ClassificationRepo(s, org_id)
    return (await s.execute(repo.select().where(DocumentClassification.document_id == document_id,
                                                DocumentClassification.is_current))).scalar_one_or_none()


async def list_entities(s: AsyncSession, org_id: UUID, document_id: UUID, *, label: str | None = None,
                        page: int | None = None, pii_only: bool = False) -> list[tuple[ExtractedEntity, int | None]]:
    repo = EntityRepo(s, org_id)
    stmt = (repo.select(ExtractedEntity, DocumentPage.page_number)
            .outerjoin(DocumentPage, DocumentPage.id == ExtractedEntity.page_id)
            .where(ExtractedEntity.document_id == document_id))
    if label:
        stmt = stmt.where(ExtractedEntity.label.in_(label.split(",")))
    if page is not None:
        stmt = stmt.where(DocumentPage.page_number == page)
    if pii_only:
        stmt = stmt.where(ExtractedEntity.is_pii.is_(True))
    stmt = stmt.order_by(DocumentPage.page_number.nulls_last(), ExtractedEntity.char_start.nulls_last(),
                         ExtractedEntity.created_at)
    return [(e, n) for e, n in (await s.execute(stmt)).all()]


async def list_fields(s: AsyncSession, org_id: UUID, document_id: UUID) -> list[tuple[ExtractedField, int | None]]:
    repo = FieldRepo(s, org_id)
    stmt = (repo.select(ExtractedField, DocumentPage.page_number)
            .outerjoin(DocumentPage, DocumentPage.id == ExtractedField.page_id)
            .where(ExtractedField.document_id == document_id).order_by(ExtractedField.field_key))
    return [(fl, n) for fl, n in (await s.execute(stmt)).all()]


def entity_out(e: ExtractedEntity, page_number: int | None) -> dict[str, Any]:
    return {"id": e.id, "label": e.label, "text": e.text, "normalized": e.normalized, "page_number": page_number,
            "bbox": bbox_out(e.bbox), "confidence": f(e.confidence), "is_pii": e.is_pii, "source": e.source}


def field_out(fl: ExtractedField, page_number: int | None) -> dict[str, Any]:
    return {"key": fl.field_key, "value": field_value(fl), "page_number": page_number, "bbox": bbox_out(fl.bbox),
            "confidence": f(fl.confidence), "is_manual": fl.is_manual}


def classification_out(c: DocumentClassification) -> dict[str, Any]:
    probs = {dt.value: float((c.probabilities or {}).get(dt.value, 0.0)) for dt in DocType}
    return {"doc_type": c.doc_type, "confidence": f(c.confidence), "probabilities": probs,
            "model_version": c.model_version, "is_manual": c.is_manual}


async def ml_fields(s: AsyncSession, org_id: UUID, document_id: UUID, doc_type: str | None) -> dict[str, Any]:
    """Current fields as `intellidoc_ml.contracts.FieldResult` keyed by field key."""
    from intellidoc_ml.contracts import FieldResult

    schema = schema_for(doc_type)
    out: dict[str, Any] = {}
    for fl, n in await list_fields(s, org_id, document_id):
        bb = bbox_out(fl.bbox)
        out[fl.field_key] = FieldResult(key=fl.field_key, value=field_value(fl), value_type=field_type(fl, schema),
                                        page_number=n, bbox=tuple(bb) if bb else None,
                                        confidence=float(fl.confidence))
    return out


async def ml_entities(s: AsyncSession, org_id: UUID, document_id: UUID) -> list[Any]:
    from intellidoc_ml.contracts import EntityResult

    out = []
    for e, n in await list_entities(s, org_id, document_id):
        bb = bbox_out(e.bbox)
        out.append(EntityResult(label=e.label, text=e.text, normalized=e.normalized, page_number=n or 1,
                                char_start=e.char_start or 0, char_end=e.char_end or 0,
                                bbox=tuple(bb) if bb else None,
                                confidence=float(e.confidence), is_pii=e.is_pii, source=e.source))
    return out


async def review_reasons(s: AsyncSession, org_id: UUID, document_id: UUID, threshold: float) -> list[str]:
    reasons: list[str] = []
    c = await get_classification(s, org_id, document_id)
    if c is not None and not c.is_manual and float(c.confidence) < threshold:
        reasons.append("low_class_conf")
    if c is not None:
        required = {sc["key"] for sc in schema_for(c.doc_type) if sc["required"]}
        if required:
            low = (await s.execute(text(
                "SELECT count(*) FROM extracted_fields WHERE org_id=:o AND document_id=:d AND NOT is_manual "
                "AND field_key = ANY(:keys) AND confidence < :t"),
                {"o": org_id, "d": document_id, "keys": list(required),
                 "t": get_settings().field_review_threshold})).scalar_one()
            if low:
                reasons.append("low_field_conf")
    lvl = (await s.execute(text("SELECT level::text FROM risk_assessments WHERE org_id=:o AND document_id=:d "
                                "AND is_current"), {"o": org_id, "d": document_id})).scalar_one_or_none()
    if lvl == "critical":
        reasons.append("critical_risk")
    return reasons


# --------------------------------------------------------------------------- writes
async def save_classification(s: AsyncSession, org_id: UUID, document_id: UUID, *, doc_type: str, confidence: float,
                              probabilities: dict[str, float], model_name: str, model_version: str,
                              is_manual: bool) -> DocumentClassification:
    await s.execute(update(DocumentClassification).where(
        DocumentClassification.org_id == org_id, DocumentClassification.document_id == document_id,
        DocumentClassification.is_current).values(is_current=False))
    await s.flush()
    c = DocumentClassification(org_id=org_id, document_id=document_id, doc_type=doc_type,
                               confidence=clamp_conf(confidence),
                               probabilities={k: float(v) for k, v in probabilities.items()},
                               model_name=model_name, model_version=model_version, is_current=True,
                               is_manual=is_manual)
    ClassificationRepo(s, org_id).add(c)
    await s.flush()
    return c


def new_entity(org_id: UUID, document_id: UUID, page_id: UUID | None, e: Any,
               source: str | None = None) -> ExtractedEntity:
    return ExtractedEntity(org_id=org_id, document_id=document_id, page_id=page_id, label=e.label, text=e.text,
                           normalized=e.normalized, char_start=e.char_start, char_end=e.char_end,
                           bbox=bbox_in(e.bbox), confidence=clamp_conf(e.confidence), is_pii=bool(e.is_pii),
                           source=source or e.source or "rule")
