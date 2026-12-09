"""Registration, login, refresh rotation with reuse detection, logout, invitation acceptance."""
from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.enums import Role
from app.core.config import get_settings
from app.core.errors import AppError, Conflict, NotFound, Unauthenticated
from app.core.security import (
    create_access_token,
    hash_password,
    new_opaque_token,
    sha256_hex,
    utcnow,
    verify_password,
)
from app.modules.audit import service as audit
from app.modules.auth.models import RefreshToken
from app.modules.auth.schemas import TokenPair, UserMe
from app.modules.users import service as users_service
from app.modules.users.models import Invitation, Organization, User

log = structlog.get_logger("auth")
# Constant dummy hash so a login for an unknown email costs the same as a real one.
_DUMMY_HASH = hash_password("dummy-password-for-timing")


async def _issue(s: AsyncSession, user: User, user_agent: str | None) -> TokenPair:
    access, ttl = create_access_token(user.id, user.org_id, user.role)
    refresh = new_opaque_token()
    rt = RefreshToken(user_id=user.id, token_hash=sha256_hex(refresh), user_agent=(user_agent or "")[:300] or None,
                      expires_at=utcnow() + timedelta(seconds=get_settings().refresh_token_ttl_seconds))
    s.add(rt)
    await s.flush()
    return TokenPair(access_token=access, refresh_token=refresh, expires_in=ttl)


async def _email_taken(s: AsyncSession, email: str) -> bool:
    return bool((await s.execute(select(func.count()).where(User.email == email))).scalar_one())


async def register(s: AsyncSession, *, org_name: str, full_name: str, email: str, password: str,
                   user_agent: str | None, ip: str | None) -> TokenPair:
    email = email.lower()
    if await _email_taken(s, email):
        raise Conflict("Email already registered", code="AUTH_EMAIL_TAKEN")
    org = Organization(name=org_name, slug=await users_service.unique_slug(s, org_name),
                       settings=users_service.default_org_settings())
    s.add(org)
    await s.flush()
    user = User(org_id=org.id, email=email, full_name=full_name, password_hash=hash_password(password),
                role=Role.admin.value, is_active=True, last_login_at=utcnow())
    s.add(user)
    await s.flush()
    pair = await _issue(s, user, user_agent)
    await audit.log(s, org.id, "auth.register", actor_id=user.id, target_type="user", target_id=user.id, ip=ip)
    await s.commit()
    return pair


def _locked_error(locked_until: datetime) -> AppError:
    retry = max(1, int((locked_until - utcnow()).total_seconds()) + 1)
    return AppError("Account temporarily locked after repeated failed logins", code="AUTH_ACCOUNT_LOCKED",
                    status_code=423, details={"retry_after": retry, "locked_until": locked_until.isoformat()})


async def login(s: AsyncSession, *, email: str, password: str, user_agent: str | None, ip: str | None) -> TokenPair:
    """Password login with persistent account lockout.

    Unknown emails get the same 401 (and a dummy argon2 verify for equal timing); they only count toward the
    per-IP / per-IP+email rate limits. For existing accounts, `login_lockout_threshold` consecutive failures
    lock the account for `login_lockout_minutes` (stored on users, so it survives restarts and works across
    processes). While locked even the correct password is refused (423 AUTH_ACCOUNT_LOCKED). Success resets.
    """
    settings = get_settings()
    user = (await s.execute(select(User).where(User.email == email.lower()))).scalar_one_or_none()
    if user is None:
        verify_password(password, _DUMMY_HASH)
        raise Unauthenticated("Invalid email or password", code="AUTH_INVALID_CREDENTIALS")
    password_ok = verify_password(password, user.password_hash)  # always verify: equal timing when locked
    if user.locked_until is not None and user.locked_until > utcnow():
        await audit.log(s, user.org_id, "auth.login_blocked_locked", target_type="user", target_id=user.id, ip=ip)
        await s.commit()
        raise _locked_error(user.locked_until)
    if not password_ok:
        count = (await s.execute(
            update(User).where(User.id == user.id)
            .values(failed_login_count=User.failed_login_count + 1)
            .returning(User.failed_login_count))).scalar_one()
        await audit.log(s, user.org_id, "auth.login_failed", target_type="user", target_id=user.id, ip=ip,
                        metadata={"consecutive_failures": count})
        threshold = settings.login_lockout_threshold
        if threshold > 0 and count >= threshold:
            until = utcnow() + timedelta(minutes=settings.login_lockout_minutes)
            await s.execute(update(User).where(User.id == user.id).values(locked_until=until, failed_login_count=0))
            await audit.log(s, user.org_id, "auth.account_locked", target_type="user", target_id=user.id, ip=ip,
                            metadata={"failures": count, "locked_until": until.isoformat(),
                                      "minutes": settings.login_lockout_minutes})
            await s.commit()
            log.warning("account_locked", user_id=str(user.id), failures=count)
            raise _locked_error(until)
        await s.commit()
        raise Unauthenticated("Invalid email or password", code="AUTH_INVALID_CREDENTIALS")
    if not user.is_active:
        raise Unauthenticated("Account is deactivated", code="AUTH_USER_INACTIVE")
    user.last_login_at = utcnow()
    user.failed_login_count = 0
    user.locked_until = None
    pair = await _issue(s, user, user_agent)
    await audit.log(s, user.org_id, "auth.login", actor_id=user.id, target_type="user", target_id=user.id, ip=ip)
    await s.commit()
    return pair


async def _revoke_all(s: AsyncSession, user_id: UUID) -> None:
    await s.execute(update(RefreshToken).where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
                    .values(revoked_at=utcnow()))


async def refresh(s: AsyncSession, *, token: str, user_agent: str | None, ip: str | None) -> TokenPair:
    rt = (await s.execute(select(RefreshToken).where(RefreshToken.token_hash == sha256_hex(token))
                          .with_for_update())).scalar_one_or_none()
    if rt is None:
        raise Unauthenticated("Invalid refresh token", code="AUTH_REFRESH_INVALID")
    user = (await s.execute(select(User).where(User.id == rt.user_id))).scalar_one()
    if rt.revoked_at is not None:
        # Reuse of a rotated/revoked token: assume theft, revoke the whole family (all sessions of the user).
        await _revoke_all(s, user.id)
        await audit.log(s, user.org_id, "auth.refresh_reuse_detected", target_type="user", target_id=user.id, ip=ip,
                        metadata={"token_id": str(rt.id)})
        await s.commit()
        log.warning("refresh_token_reuse", user_id=str(user.id))
        raise Unauthenticated("Refresh token reuse detected; all sessions revoked", code="AUTH_REFRESH_REUSED")
    if rt.expires_at <= utcnow():
        raise Unauthenticated("Refresh token expired", code="AUTH_REFRESH_EXPIRED")
    if not user.is_active:
        raise Unauthenticated("Account is deactivated", code="AUTH_USER_INACTIVE")
    pair = await _issue(s, user, user_agent)
    new_id = (await s.execute(select(RefreshToken.id).where(
        RefreshToken.token_hash == sha256_hex(pair.refresh_token)))).scalar_one()
    rt.revoked_at = utcnow()
    rt.replaced_by = new_id
    await s.commit()
    return pair


async def logout(s: AsyncSession, *, token: str, user_id: UUID) -> None:
    rt = (await s.execute(
        select(RefreshToken).where(RefreshToken.token_hash == sha256_hex(token)))).scalar_one_or_none()
    if rt is not None and rt.user_id == user_id and rt.revoked_at is None:
        rt.revoked_at = utcnow()
    await s.commit()


async def me(s: AsyncSession, user_id: UUID) -> UserMe:
    row = (await s.execute(select(User, Organization).join(Organization, Organization.id == User.org_id)
                           .where(User.id == user_id))).first()
    if row is None:
        raise NotFound("User not found")
    u, o = row
    return UserMe(id=u.id, email=u.email, full_name=u.full_name, role=Role(u.role),
                  org={"id": o.id, "name": o.name, "slug": o.slug})


async def accept_invitation(s: AsyncSession, *, token: str, full_name: str, password: str,
                            user_agent: str | None, ip: str | None) -> TokenPair:
    inv = (await s.execute(select(Invitation).where(Invitation.token_hash == sha256_hex(token))
                           .with_for_update())).scalar_one_or_none()
    if inv is None or inv.accepted_at is not None or inv.expires_at <= utcnow():
        raise NotFound("Invitation not found, expired or already used", code="AUTH_INVITATION_INVALID")
    if await _email_taken(s, inv.email):
        raise Conflict("Email already registered", code="AUTH_EMAIL_TAKEN")
    user = User(org_id=inv.org_id, email=inv.email, full_name=full_name, password_hash=hash_password(password),
                role=inv.role, is_active=True, last_login_at=utcnow())
    s.add(user)
    inv.accepted_at = utcnow()
    await s.flush()
    pair = await _issue(s, user, user_agent)
    await audit.log(s, inv.org_id, "auth.invitation_accepted", actor_id=user.id, target_type="invitation",
                    target_id=inv.id, ip=ip)
    await s.commit()
    return pair
