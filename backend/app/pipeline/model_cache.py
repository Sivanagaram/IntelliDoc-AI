"""Model versions: inventory cache for job_stage_runs.model_versions + hot-reload of activated registry versions.

`ModelSync.check()` compares the registry's active versions (ml_models, the source of truth) with what this
process has loaded and calls `ml.reload_model(name, version)` (MLService v1.1) for every difference. The worker
calls it before each job claim (throttled by WORKER_MODEL_SYNC_SECONDS); the API calls it at startup and
applies activations synchronously in POST /models/{id}/activate.
"""
from __future__ import annotations

import time
from typing import Any

import structlog
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.ml import MLNotAvailable, get_ml, run_ml

log = structlog.get_logger("model_cache")
_inventory: list[dict[str, Any]] | None = None


def inventory(ml: Any) -> list[dict[str, Any]]:
    global _inventory
    if _inventory is None:
        try:
            _inventory = list(ml.model_inventory())
        except Exception:  # noqa: BLE001
            _inventory = []
    return _inventory


def versions_for(ml: Any, *tasks: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in inventory(ml):
        if not tasks or m.get("task") in tasks:
            out[str(m.get("name"))] = str(m.get("version"))
    return out


def reset() -> None:
    global _inventory
    _inventory = None


def loaded_versions(items: list[dict[str, Any]]) -> dict[str, str]:
    """name -> version the ML layer reports as loaded (flagged is_active/active, else the last one listed)."""
    by_name: dict[str, list[dict[str, Any]]] = {}
    for i in items:
        if i.get("name") and i.get("version") is not None:
            by_name.setdefault(str(i["name"]), []).append(i)
    return {name: str(next((i for i in lst if i.get("is_active") or i.get("active")), lst[-1])["version"])
            for name, lst in by_name.items()}


class ModelSync:
    def __init__(self) -> None:
        self.applied: dict[str, str] | None = None
        self.failed: set[tuple[str, str]] = set()
        self._last = 0.0

    def mark_applied(self, name: str, version: str) -> None:
        if self.applied is None:
            self.applied = {}
        self.applied[name] = version
        self.failed.discard((name, version))

    async def check(self, *, force: bool = False) -> list[tuple[str, str]]:
        """Reload models whose active registry version differs from the loaded one. Returns what was reloaded."""
        now = time.monotonic()
        if not force and now - self._last < get_settings().worker_model_sync_seconds:
            return []
        self._last = now
        try:
            ml = get_ml()
        except MLNotAvailable:
            return []
        reload_fn = getattr(ml, "reload_model", None)
        if not callable(reload_fn):
            return []
        if self.applied is None:
            try:
                self.applied = loaded_versions(list(await run_ml(ml.model_inventory)))
            except Exception:  # noqa: BLE001
                self.applied = {}
        async with get_sessionmaker()() as s:
            active = (await s.execute(text("SELECT name, version FROM ml_models WHERE is_active"))).all()
        reloaded: list[tuple[str, str]] = []
        for name, version in active:
            if self.applied.get(name) == version or (name, version) in self.failed:
                continue
            t0 = time.perf_counter()
            try:
                await run_ml(reload_fn, name, version)
            except Exception as exc:  # noqa: BLE001
                self.failed.add((name, version))
                log.error("model_reload_failed", name=name, version=version, error=str(exc))
                continue
            self.applied[name] = version
            reloaded.append((name, version))
            log.info("model_reloaded", name=name, version=version, seconds=round(time.perf_counter() - t0, 2))
        if reloaded:
            reset()  # refresh cached inventory for model_versions bookkeeping
        return reloaded


model_sync = ModelSync()
