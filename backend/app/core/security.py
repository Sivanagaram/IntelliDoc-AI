"""Password hashing (argon2id), JWT access tokens, refresh-token helpers, current-user + RBAC dependencies."""
from __future__ import annotations

import hashlib
import secrets
import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Depends, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.enums import ROLE_RANK, Role
from app.core.config import get_settings
from app.core.db import get_session
from app.core.errors import Forbidden, RateLimited, Unauthenticated

_hasher = PasswordHasher()  # argon2id defaults


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def sha256_hex(value: str | bytes) -> str:
    data = value.encode() if isinstance(value, str) else value
    return hashlib.sha256(data).hexdigest()


def new_opaque_token() -> str:
    return secrets.token_urlsafe(48)


def utcnow() -> datetime:
    return datetime.now(UTC)


def create_access_token(user_id: UUID, org_id: UUID, role: str) -> tuple[str, int]:
    s = get_settings()
    now = utcnow()
    payload = {"sub": str(user_id), "org": str(org_id), "role": role, "type": "access",
               "iat": int(now.timestamp()),
               "exp": int((now + timedelta(seconds=s.access_token_ttl_seconds)).timestamp()),
               "jti": uuid.uuid4().hex}
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm), s.access_token_ttl_seconds


def decode_access_token(token: str) -> dict[str, Any]:
    s = get_settings()
    try:
        payload = jwt.decode(token, s.jwt_secret, algorithms=[s.jwt_algorithm])
    except jwt.ExpiredSignatureError as exc:
        raise Unauthenticated("Access token expired", code="AUTH_TOKEN_EXPIRED") from exc
    except jwt.PyJWTError as exc:
        raise Unauthenticated("Invalid access token", code="AUTH_TOKEN_INVALID") from exc
    if payload.get("type") != "access":
        raise Unauthenticated("Invalid access token", code="AUTH_TOKEN_INVALID")
    return payload


@dataclass(frozen=True)
class CurrentUser:
    id: UUID
    org_id: UUID
    role: Role
    email: str
    full_name: str

    def has_role(self, minimum: Role) -> bool:
        return ROLE_RANK[self.role] >= ROLE_RANK[minimum]


def _extract_token(request: Request) -> str | None:
    auth = request.headers.get("authorization")
    if auth and auth.lower().startswith("bearer "):
        return auth[7:].strip()
    # EventSource / <img> cannot send headers: allow ?access_token= on GET requests.
    if request.method == "GET":
        return request.query_params.get("access_token")
    return None


async def get_current_user(request: Request, s: AsyncSession = Depends(get_session)) -> CurrentUser:
    token = _extract_token(request)
    if not token:
        raise Unauthenticated("Missing bearer token")
    payload = decode_access_token(token)
    try:
        uid = UUID(payload["sub"])
    except (KeyError, ValueError) as exc:
        raise Unauthenticated("Invalid access token", code="AUTH_TOKEN_INVALID") from exc
    row = (await s.execute(text("SELECT id, org_id, role::text AS role, is_active, email, full_name FROM users "
                                "WHERE id = :id"), {"id": uid})).mappings().first()
    if row is None or not row["is_active"]:
        raise Unauthenticated("User is inactive or no longer exists", code="AUTH_USER_INACTIVE")
    user = CurrentUser(id=row["id"], org_id=row["org_id"], role=Role(row["role"]), email=row["email"],
                       full_name=row["full_name"])
    request.state.user = user
    import structlog

    structlog.contextvars.bind_contextvars(org_id=str(user.org_id), user_id=str(user.id))
    return user


def require_role(minimum: Role | str):
    minimum = Role(minimum)

    async def _dep(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if not user.has_role(minimum):
            raise Forbidden(f"Requires role '{minimum.value}' or higher", details={"required_role": minimum.value})
        return user

    return _dep


# --------------------------------------------------------------------------- rate limiting (in-process)
class RateLimiter:
    """Sliding-window limiter keyed by (bucket, client ip). Per-process; good enough for a single API node."""

    def __init__(self) -> None:
        self._hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def check(self, bucket: str, key: str, limit: int, window: float = 60.0) -> None:
        if limit <= 0:
            return
        now = time.monotonic()
        q = self._hits[(bucket, key)]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= limit:
            retry = int(window - (now - q[0])) + 1
            raise RateLimited("Too many requests, slow down", details={"retry_after_seconds": retry})
        q.append(now)

    def reset(self) -> None:
        self._hits.clear()


rate_limiter = RateLimiter()


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


RATE_LIMIT_SETTINGS = {
    "login": "rate_limit_login_per_minute",
    "login_email": "rate_limit_login_email_per_minute",
    "register": "rate_limit_register_per_minute",   # register + invitation accept share this bucket
    "refresh": "rate_limit_refresh_per_minute",
    "upload": "rate_limit_upload_per_minute",
}


def bucket_limit(bucket: str) -> int:
    return int(getattr(get_settings(), RATE_LIMIT_SETTINGS[bucket]))


def rate_limit(bucket: str):
    if bucket not in RATE_LIMIT_SETTINGS:
        raise ValueError(f"unknown rate-limit bucket {bucket!r}")

    async def _dep(request: Request) -> None:
        rate_limiter.check(bucket, client_ip(request), bucket_limit(bucket))

    return _dep
