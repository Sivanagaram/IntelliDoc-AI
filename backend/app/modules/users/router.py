from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.enums import Role
from app.core.db import get_session
from app.core.pagination import Page, paginate
from app.core.security import CurrentUser, get_current_user, require_role
from app.modules.users import service
from app.modules.users.models import User
from app.modules.users.schemas import (
    InvitationCreate,
    InvitationOut,
    Organization,
    OrganizationPatch,
    UserOut,
    UserPatch,
)

router = APIRouter(tags=["users"])


@router.get("/users", response_model=Page[UserOut])
async def list_users(role: Role | None = None, limit: int = 25, cursor: str | None = None,
                     user: CurrentUser = Depends(require_role("admin")),
                     s: AsyncSession = Depends(get_session)) -> Page[UserOut]:
    repo = service.UserRepo(s, user.org_id)
    stmt = repo.select()
    if role:
        stmt = stmt.where(User.role == role.value)
    stmt = stmt.order_by(User.created_at.asc(), User.id)
    rows, nxt, total = await paginate(s, stmt, limit=limit, cursor=cursor, sort="users")
    return Page[UserOut](items=[UserOut.model_validate(r[0]) for r in rows], next_cursor=nxt, total=total)


@router.patch("/users/{user_id}", response_model=UserOut)
async def patch_user(user_id: UUID, body: UserPatch, user: CurrentUser = Depends(require_role("admin")),
                     s: AsyncSession = Depends(get_session)) -> UserOut:
    return UserOut.model_validate(await service.patch_user(s, user, user_id, body))


@router.post("/users/invitations", response_model=InvitationOut, status_code=201)
async def invite(body: InvitationCreate, user: CurrentUser = Depends(require_role("admin")),
                 s: AsyncSession = Depends(get_session)) -> InvitationOut:
    return await service.create_invitation(s, user, body.email, body.role.value)


@router.get("/organization", response_model=Organization)
async def get_organization(user: CurrentUser = Depends(get_current_user),
                           s: AsyncSession = Depends(get_session)) -> Organization:
    return Organization.model_validate(service.org_out(await service.get_org(s, user.org_id)))


@router.patch("/organization", response_model=Organization)
async def patch_organization(body: OrganizationPatch, user: CurrentUser = Depends(require_role("admin")),
                             s: AsyncSession = Depends(get_session)) -> Organization:
    return Organization.model_validate(service.org_out(await service.patch_org(s, user, body)))
