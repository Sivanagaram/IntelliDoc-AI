from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import Field as PField

from app.contracts.enums import DocType
from app.core.schemas import Schema


class Classification(Schema):
    doc_type: DocType
    confidence: float
    probabilities: dict[str, float]
    model_version: str
    is_manual: bool


class ClassificationPut(Schema):
    doc_type: DocType


class Entity(Schema):
    id: UUID
    label: str
    text: str
    normalized: str | None
    page_number: int | None
    bbox: list[float] | None
    confidence: float
    is_pii: bool
    source: str


class EntityCreate(Schema):
    label: str = PField(min_length=1, max_length=64)
    text: str = PField(min_length=1, max_length=2000)
    page_number: int = PField(ge=1)
    bbox: list[float] | None = PField(None, min_length=4, max_length=4)


class FieldSchemaOut(Schema):
    key: str
    label: str
    type: Literal["string", "number", "date", "money", "line_items"] | str
    required: bool


class FieldOut(Schema):
    key: str
    value: Any
    page_number: int | None
    bbox: list[float] | None
    confidence: float
    is_manual: bool


class FieldsResponse(Schema):
    doc_type: DocType | None
    schema_: list[FieldSchemaOut] = PField(alias="schema", serialization_alias="schema")
    fields: list[FieldOut]


class FieldPatch(Schema):
    value: Any
