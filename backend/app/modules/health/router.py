from __future__ import annotations

import importlib.util
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.storage import get_storage

router = APIRouter(tags=["system"])


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "version": get_settings().version}


@router.get("/health/ready")
async def ready() -> JSONResponse:
    checks: dict[str, Any] = {}
    try:
        async with get_sessionmaker()() as s:
            await s.execute(text("SELECT 1"))
            rev = (await s.execute(text("SELECT version_num FROM alembic_version"))).scalar_one_or_none()
        checks["database"] = {"ok": True, "migration": rev}
    except Exception as exc:  # noqa: BLE001
        checks["database"] = {"ok": False, "error": str(exc)[:300]}
    try:
        checks["storage"] = {"ok": get_storage().healthy()}
    except Exception as exc:  # noqa: BLE001
        checks["storage"] = {"ok": False, "error": str(exc)[:300]}
    faiss_dir = get_settings().faiss_dir
    try:
        faiss_dir.mkdir(parents=True, exist_ok=True)
        checks["faiss_dir"] = {"ok": faiss_dir.is_dir(), "path": str(faiss_dir)}
    except OSError as exc:
        checks["faiss_dir"] = {"ok": False, "error": str(exc)}
    from app.core import ml as ml_mod

    loaded = ml_mod._ml is not None
    try:
        importable = loaded or importlib.util.find_spec("intellidoc_ml.service") is not None
    except (ImportError, ValueError):
        importable = False
    checks["ml"] = {"ok": bool(importable), "loaded": loaded, "warm": bool(ml_mod.warm_state["warm"]),
                    "warming": bool(ml_mod.warm_state["warming"]), "warmup_seconds": ml_mod.warm_state["seconds"],
                    "warmup_error": ml_mod.warm_state["error"],
                    "implementation": type(ml_mod._ml).__name__ if loaded else None}
    ok = all(c.get("ok") for c in checks.values())
    return JSONResponse({"status": "ok" if ok else "degraded", "version": get_settings().version, "checks": checks},
                        status_code=200 if checks["database"]["ok"] else 503)
