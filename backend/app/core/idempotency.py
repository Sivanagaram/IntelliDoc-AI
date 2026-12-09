"""Best-effort Idempotency-Key support (per process, 24h TTL) for POST /documents and /reprocess."""
from __future__ import annotations

import time
from typing import Any

_TTL = 24 * 3600
_store: dict[tuple[str, str, str], tuple[float, Any]] = {}


def get(scope: str, user_id: str, key: str | None) -> Any | None:
    if not key:
        return None
    hit = _store.get((scope, user_id, key))
    if hit is None:
        return None
    ts, value = hit
    if time.time() - ts > _TTL:
        _store.pop((scope, user_id, key), None)
        return None
    return value


def put(scope: str, user_id: str, key: str | None, value: Any) -> None:
    if not key:
        return
    if len(_store) > 10_000:
        cutoff = time.time() - _TTL
        for k in [k for k, (ts, _) in _store.items() if ts < cutoff]:
            _store.pop(k, None)
    _store[(scope, user_id, key)] = (time.time(), value)
