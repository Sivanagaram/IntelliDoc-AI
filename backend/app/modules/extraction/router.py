from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.errors import NotFound, ValidationFailed
from app.core.security import CurrentUser, require_role, utcnow
from app.modules.audit import service as audit
from app.modules.documents import service as docs
from app.modules.extraction import service as ex
from app.modules.extraction.models import ExtractedEntity, ExtractedField
from app.modules.extraction.schemas import (
    Classification,
    ClassificationPut,
    Entity,
    EntityCreate,
    FieldOut,
    FieldPatch,
    FieldSchemaOut,
    FieldsResponse,
)
from app.modules.review import service as review

router = APIRouter(tags=["extraction"])


@router.get("/documents/{document_id}/classification", response_model=Classification)
async def get_classification(document_id: UUID, user: CurrentUser = Depends(require_role("viewer")),
                             s: AsyncSession = Depends(get_session)) -> Classification:
    await docs.get_document(s, user.org_id, document_id)
    c = await ex.get_classification(s, user.org_id, document_id)
    if c is None:
        raise NotFound("Document has not been classified yet", code="CLASSIFICATION_NOT_FOUND")
    return Classification(**ex.classification_out(c))


@router.put("/documents/{document_id}/classification", response_model=Classification)
async def put_classification(document_id: UUID, body: ClassificationPut,
                             user: CurrentUser = Depends(require_role("reviewer")),
                             s: AsyncSession = Depends(get_session)) -> Classification:
    from app.modules.jobs import service as jobs_service

    doc = await docs.get_document(s, user.org_id, document_id)
    old = await ex.get_classification(s, user.org_id, document_id)
    old_val = {"doc_type": old.doc_type, "confidence": float(old.confidence)} if old else None
    probs = {body.doc_type.value: 1.0}
    c = await ex.save_classification(s, user.org_id, document_id, doc_type=body.doc_type.value, confidence=1.0,
                                     probabilities=probs, model_name="manual", model_version="manual",
                                     is_manual=True)
    doc.doc_type = body.doc_type.value
    doc.status = "queued"
    doc.updated_at = utcnow()
    await review.record(s, user.org_id, document_id, "classification", None, old_val,
                        {"doc_type": body.doc_type.value}, user.id)
    await jobs_service.enqueue(s, user.org_id, document_id, ["extract", "embed_index", "risk", "summarize"],
                               requested_by=user.id, priority=3)
    await audit.log(s, user.org_id, "review.classification", actor_id=user.id, target_type="document",
                    target_id=document_id, metadata={"old": old_val, "new": body.doc_type.value})
    await s.commit()
    return Classification(**ex.classification_out(c))


@router.get("/documents/{document_id}/entities", response_model=list[Entity])
async def get_entities(document_id: UUID, label: str | None = None, page: int | None = None, pii_only: bool = False,
                       user: CurrentUser = Depends(require_role("viewer")),
                       s: AsyncSession = Depends(get_session)) -> list[Entity]:
    await docs.get_document(s, user.org_id, document_id)
    rows = await ex.list_entities(s, user.org_id, document_id, label=label, page=page, pii_only=pii_only)
    return [Entity(**ex.entity_out(e, n)) for e, n in rows]


@router.post("/documents/{document_id}/entities", response_model=Entity, status_code=201)
async def add_entity(document_id: UUID, body: EntityCreate, user: CurrentUser = Depends(require_role("reviewer")),
                     s: AsyncSession = Depends(get_session)) -> Entity:
    await docs.get_document(s, user.org_id, document_id)
    pages = await ex.page_map(s, user.org_id, document_id)
    if body.page_number not in pages:
        raise ValidationFailed("page_number does not exist", details={"page_number": body.page_number})
    e = ExtractedEntity(org_id=user.org_id, document_id=document_id, page_id=pages[body.page_number],
                        label=body.label.upper(), text=body.text, normalized=None, bbox=body.bbox,
                        confidence=ex.clamp_conf(1.0), is_pii=False, source="manual")
    ex.EntityRepo(s, user.org_id).add(e)
    await s.flush()
    await review.record(s, user.org_id, document_id, "entity", e.id, None,
                        {"action": "add", "label": e.label, "text": e.text, "page_number": body.page_number}, user.id)
    await s.commit()
    return Entity(**ex.entity_out(e, body.page_number))


@router.delete("/documents/{document_id}/entities/{entity_id}", status_code=204)
async def delete_entity(document_id: UUID, entity_id: UUID, user: CurrentUser = Depends(require_role("reviewer")),
                        s: AsyncSession = Depends(get_session)) -> Response:
    await docs.get_document(s, user.org_id, document_id)
    repo = ex.EntityRepo(s, user.org_id)
    e = (await s.execute(repo.select().where(ExtractedEntity.id == entity_id,
                                             ExtractedEntity.document_id == document_id))).scalar_one_or_none()
    if e is None:
        raise NotFound("Entity not found", code="ENTITY_NOT_FOUND")
    await review.record(s, user.org_id, document_id, "entity", e.id,
                        {"label": e.label, "text": e.text, "normalized": e.normalized}, {"action": "delete"}, user.id)
    await s.delete(e)
    await s.commit()
    return Response(status_code=204)


@router.get("/documents/{document_id}/fields", response_model=FieldsResponse)
async def get_fields(document_id: UUID, user: CurrentUser = Depends(require_role("viewer")),
                     s: AsyncSession = Depends(get_session)) -> FieldsResponse:
    doc = await docs.get_document(s, user.org_id, document_id)
    rows = await ex.list_fields(s, user.org_id, document_id)
    from app.contracts.enums import DocType

    return FieldsResponse(doc_type=DocType(doc.doc_type) if doc.doc_type else None,
                          schema_=[FieldSchemaOut(**x) for x in ex.schema_for(doc.doc_type)],
                          fields=[FieldOut(**ex.field_out(fl, n)) for fl, n in rows])


@router.patch("/documents/{document_id}/fields/{field_key}", response_model=FieldOut)
async def patch_field(document_id: UUID, field_key: str, body: FieldPatch,
                      user: CurrentUser = Depends(require_role("reviewer")),
                      s: AsyncSession = Depends(get_session)) -> FieldOut:
    doc = await docs.get_document(s, user.org_id, document_id)
    schema = ex.schema_for(doc.doc_type)
    repo = ex.FieldRepo(s, user.org_id)
    fl = (await s.execute(repo.select().where(ExtractedField.document_id == document_id,
                                              ExtractedField.field_key == field_key))).scalar_one_or_none()
    known = {sc["key"]: sc for sc in schema}
    if fl is None and schema and field_key not in known:
        raise NotFound("Unknown field for this document type", code="FIELD_NOT_FOUND",
                       details={"field_key": field_key, "doc_type": doc.doc_type})
    vtype = ex.field_type(fl, schema) if fl is not None else known.get(field_key, {}).get("type", "string")
    value: Any = body.value
    if vtype in ("number", "money") and value is not None:
        try:
            value = float(str(value).replace(",", ""))
        except ValueError as exc:
            raise ValidationFailed("value must be numeric", details={"field_key": field_key}) from exc
    cols = ex.field_columns(value, vtype)
    old_val = ex.field_value(fl) if fl is not None else None
    if fl is None:
        fl = ExtractedField(org_id=user.org_id, document_id=document_id, field_key=field_key,
                            confidence=ex.clamp_conf(1.0), is_manual=True, **cols)
        repo.add(fl)
    else:
        for k, v in cols.items():
            setattr(fl, k, v)
        fl.is_manual = True
        fl.confidence = ex.clamp_conf(1.0)
        fl.updated_at = utcnow()
    await s.flush()
    await review.record(s, user.org_id, document_id, "field", fl.id, {"key": field_key, "value": old_val},
                        {"key": field_key, "value": value}, user.id)
    await s.commit()
    page_number = None
    if fl.page_id:
        from app.modules.documents.models import DocumentPage

        page_number = (await s.execute(select(DocumentPage.page_number).where(
            DocumentPage.id == fl.page_id))).scalar_one_or_none()
    return FieldOut(**ex.field_out(fl, page_number))


@router.get("/field-schemas", response_model=dict[str, list[FieldSchemaOut]])
async def field_schemas(user: CurrentUser = Depends(require_role("viewer"))) -> dict[str, list[FieldSchemaOut]]:
    from app.contracts.enums import DocType

    allf = ex.field_schemas()
    return {dt.value: [FieldSchemaOut(**x) for x in allf.get(dt.value, [])] for dt in DocType}
