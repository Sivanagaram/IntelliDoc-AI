from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.enums import ModelTask
from app.core.db import get_session
from app.core.schemas import Schema
from app.core.security import CurrentUser, require_role
from app.modules.audit import service as audit
from app.modules.models_registry import service

router = APIRouter(tags=["models"])


class MLModelOut(Schema):
    id: UUID
    name: str
    task: ModelTask
    version: str
    framework: str
    metrics: dict[str, Any]
    is_active: bool
    activated_at: datetime | None
    created_at: datetime


@router.get("/models", response_model=list[MLModelOut])
async def list_models(task: ModelTask | None = None, user: CurrentUser = Depends(require_role("admin")),
                      s: AsyncSession = Depends(get_session)) -> list[MLModelOut]:
    return [MLModelOut.model_validate(m) for m in await service.list_models(s, task.value if task else None)]


@router.post("/models/{model_id}/activate", response_model=MLModelOut)
async def activate(model_id: UUID, user: CurrentUser = Depends(require_role("admin")),
                   s: AsyncSession = Depends(get_session)) -> MLModelOut:
    m = await service.activate(s, model_id, user.id)
    await audit.log(s, user.org_id, "models.activate", actor_id=user.id, target_type="ml_model", target_id=m.id,
                    metadata={"name": m.name, "version": m.version})
    await s.commit()
    return MLModelOut.model_validate(m)
