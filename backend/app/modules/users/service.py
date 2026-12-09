"""Users / organizations / invitations business logic. Public helpers used by other modules:
`get_org_settings(s, org_id)`.
"""
from __future__ import annotations

import re
import secrets
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import Conflict, NotFound
from app.core.repository import TenantScopedRepository
from app.core.security import CurrentUser, new_opaque_token, sha256_hex, utcnow
from app.modules.audit import service as audit
from app.modules.users.models import Invitation, Organization, User
from app.modules.users.schemas import InvitationOut, OrganizationPatch, OrgSettings, UserPatch


class UserRepo(TenantScopedRepository[User]):
    model = User


class InvitationRepo(TenantScopedRepository[Invitation]):
    model = Invitation


def default_org_settings() -> dict[str, Any]:
    s = get_settings()
    return {"llm_provider": s.default_llm_provider, "redact_pii": s.default_redact_pii,
            "review_threshold": s.default_review_threshold, "retention_days": s.default_retention_days}


def merged_settings(raw: dict[str, Any] | None) -> dict[str, Any]:
    out = default_org_settings()
    out.update({k: v for k, v in (raw or {}).items() if v is not None})
    return OrgSettings(**{k: out[k] for k in OrgSettings.model_fields if k in out}).model_dump() | {
        k: v for k, v in out.items() if k not in OrgSettings.model_fields}


async def get_org_settings(s: AsyncSession, org_id: UUID) -> dict[str, Any]:
    raw = (await s.execute(select(Organization.settings).where(Organization.id == org_id))).scalar_one_or_none()
    return merged_settings(raw)


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48]
    return slug or "org"


async def unique_slug(s: AsyncSession, name: str) -> str:
    base = slugify(name)
    slug = base
    while (await s.execute(select(func.count()).where(Organization.slug == slug))).scalar_one():
        slug = f"{base}-{secrets.token_hex(3)}"
    return slug


def org_out(org: Organization) -> dict[str, Any]:
    return {"id": org.id, "name": org.name, "slug": org.slug, "settings": merged_settings(org.settings),
            "created_at": org.created_at, "updated_at": org.updated_at}


async def get_org(s: AsyncSession, org_id: UUID) -> Organization:
    org = (await s.execute(select(Organization).where(Organization.id == org_id))).scalar_one_or_none()
    if org is None:
        raise NotFound("Organization not found", code="ORG_NOT_FOUND")
    return org


async def patch_org(s: AsyncSession, user: CurrentUser, body: OrganizationPatch) -> Organization:
    org = await get_org(s, user.org_id)
    if body.name is not None:
        org.name = body.name
    if body.settings is not None:
        current = merged_settings(org.settings)
        current.update(body.settings.model_dump(exclude_none=True))
        org.settings = current
    org.updated_at = utcnow()
    await audit.log(s, user.org_id, "organization.update", actor_id=user.id, target_type="organization",
                    target_id=org.id, metadata=body.model_dump(exclude_none=True))
    await s.commit()
    await s.refresh(org)
    return org


async def patch_user(s: AsyncSession, actor: CurrentUser, user_id: UUID, body: UserPatch) -> User:
    repo = UserRepo(s, actor.org_id)
    target = await repo.get(user_id)
    if target is None:
        raise NotFound("User not found", code="USER_NOT_FOUND")
    changes = body.model_dump(exclude_none=True)
    if target.id == actor.id and (changes.get("is_active") is False or
                                  ("role" in changes and changes["role"] != "admin")):
        raise Conflict("You cannot demote or deactivate yourself", code="USER_SELF_MODIFY")
    for k, v in changes.items():
        setattr(target, k, v.value if hasattr(v, "value") else v)
    target.updated_at = utcnow()
    await audit.log(s, actor.org_id, "user.update", actor_id=actor.id, target_type="user", target_id=target.id,
                    metadata={k: str(v) for k, v in changes.items()})
    await s.commit()
    await s.refresh(target)
    return target


async def create_invitation(s: AsyncSession, actor: CurrentUser, email: str, role: str) -> InvitationOut:
    email = email.lower()
    if (await s.execute(select(func.count()).where(User.email == email))).scalar_one():
        raise Conflict("A user with this email already exists", code="AUTH_EMAIL_TAKEN")
    token = new_opaque_token()
    inv = Invitation(org_id=actor.org_id, email=email, role=role, token_hash=sha256_hex(token),
                     expires_at=utcnow() + timedelta(seconds=get_settings().invitation_ttl_seconds),
                     invited_by=actor.id)
    InvitationRepo(s, actor.org_id).add(inv)
    await s.flush()
    await audit.log(s, actor.org_id, "user.invite", actor_id=actor.id, target_type="invitation", target_id=inv.id,
                    metadata={"email": email, "role": role})
    await s.commit()
    await s.refresh(inv)
    return InvitationOut(id=inv.id, email=inv.email, role=inv.role, expires_at=inv.expires_at,
                         accepted_at=inv.accepted_at, created_at=inv.created_at, token=token,
                         accept_url=f"/accept-invite?token={token}")
