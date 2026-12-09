"""Shared Pydantic base + small conversion helpers."""
from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict


class Schema(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


def f(v: Decimal | float | int | None) -> float | None:
    return None if v is None else float(v)


def bbox_out(v: Sequence[Any] | None) -> list[float] | None:
    if v is None:
        return None
    vals = [float(x) for x in v]
    return vals if len(vals) == 4 else None


def bbox_in(v: Sequence[Any] | None) -> list[float] | None:
    if v is None:
        return None
    vals = [float(x) for x in v]
    return vals if len(vals) == 4 else None
