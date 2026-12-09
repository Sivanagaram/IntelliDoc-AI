from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.pagination import Page, paginate
from app.core.repository import TenantScopedRepository
from app.core.schemas import Schema
from app.core.security import CurrentUser, require_role
from app.modules.audit.models import AuditLog
from app.modules.users.models import User

router = APIRouter(tags=["audit"])


class Actor(Schema):
    id: UUID
    full_name: str


class AuditLogOut(Schema):
    id: int
    actor: Actor | None
    action: str
    target_type: str | None
    target_id: UUID | None
    metadata: dict[str, Any]
    ip_address: str | None
    created_at: datetime


class AuditRepo(TenantScopedRepository[AuditLog]):
    model = AuditLog


@router.get("/audit-logs", response_model=Page[AuditLogOut])
async def list_audit_logs(
    action: str | None = None, actor_id: UUID | None = None, target_id: UUID | None = None,
    from_: datetime | None = Query(None, alias="from"), to: datetime | None = None,
    limit: int = 50, cursor: str | None = None,
    user: CurrentUser = Depends(require_role("admin")), s: AsyncSession = Depends(get_session),
) -> Page[AuditLogOut]:
    repo = AuditRepo(s, user.org_id)
    stmt = repo.scoped(select(AuditLog, User.full_name).outerjoin(User, User.id == AuditLog.actor_user_id))
    if action:
        stmt = stmt.where(AuditLog.action.like(action[:-1] + "%") if action.endswith("*")
                          else AuditLog.action == action)
    if actor_id:
        stmt = stmt.where(AuditLog.actor_user_id == actor_id)
    if target_id:
        stmt = stmt.where(AuditLog.target_id == target_id)
    if from_:
        stmt = stmt.where(AuditLog.created_at >= from_)
    if to:
        stmt = stmt.where(AuditLog.created_at <= to)
    stmt = stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
    rows, nxt, total = await paginate(s, stmt, limit=limit, cursor=cursor, sort="audit")
    items = [AuditLogOut(id=a.id, actor=Actor(id=a.actor_user_id, full_name=name) if a.actor_user_id else None,
                         action=a.action, target_type=a.target_type, target_id=a.target_id, metadata=a.metadata_ or {},
                         ip_address=str(a.ip_address) if a.ip_address else None, created_at=a.created_at)
             for a, name in rows]
    return Page[AuditLogOut](items=items, next_cursor=nxt, total=total)
