"""Cursor pagination: `{items, next_cursor, total}`.

Cursors are opaque base64url tokens. Internally they carry an offset plus a fingerprint of the
sort so a cursor cannot be replayed against a different ordering.
"""
from __future__ import annotations

import base64
import json
from typing import Generic, TypeVar, TypeVarTuple

from pydantic import BaseModel
from sqlalchemy import Row, Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationFailed

T = TypeVar("T")
Ts = TypeVarTuple("Ts")

MAX_LIMIT = 200


class Page(BaseModel, Generic[T]):
    items: list[T]
    next_cursor: str | None
    total: int


def encode_cursor(offset: int, sort: str = "") -> str:
    raw = json.dumps({"o": offset, "s": sort}, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str | None, sort: str = "") -> int:
    if not cursor:
        return 0
    try:
        pad = "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(cursor + pad))
        offset = int(data["o"])
        if data.get("s", "") != sort or offset < 0:
            raise ValueError
        return offset
    except Exception as exc:  # noqa: BLE001
        raise ValidationFailed("Invalid cursor", code="INVALID_CURSOR") from exc


def clamp_limit(limit: int | None, default: int = 25) -> int:
    if limit is None:
        return default
    if limit < 1 or limit > MAX_LIMIT:
        raise ValidationFailed(f"limit must be between 1 and {MAX_LIMIT}")
    return limit


async def paginate(s: AsyncSession, stmt: Select[*Ts], *, limit: int | None, cursor: str | None,
                   sort: str = "") -> tuple[list[Row[*Ts]], str | None, int]:
    """Run `stmt` (already ordered) with offset paging. Returns (rows, next_cursor, total)."""
    lim = clamp_limit(limit)
    offset = decode_cursor(cursor, sort)
    total = (await s.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one()
    rows = list((await s.execute(stmt.offset(offset).limit(lim))).all())
    nxt = encode_cursor(offset + lim, sort) if offset + lim < total else None
    return rows, nxt, int(total)
