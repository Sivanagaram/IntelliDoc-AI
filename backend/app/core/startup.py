"""Startup tasks shared by the API and the worker: seed global risk rules, sync the model registry."""
from __future__ import annotations

import structlog

from app.core.db import get_sessionmaker
from app.core.ml import MLNotAvailable, get_ml, run_ml

log = structlog.get_logger("startup")


async def bootstrap_ml_data() -> dict[str, object]:
    from app.modules.models_registry import service as models_service
    from app.modules.risk import service as risk_service

    out: dict[str, object] = {}
    try:
        ml = await run_ml(get_ml)
    except MLNotAvailable as exc:
        log.warning("ml_unavailable", error=str(exc))
        return {"ml": False, "error": str(exc)}
    out["ml"] = type(ml).__name__
    try:
        defaults = await run_ml(ml.default_risk_rules)
        async with get_sessionmaker()() as s:
            out["rules_seeded"] = await risk_service.seed_default_rules(s, list(defaults))
    except Exception as exc:  # noqa: BLE001
        log.exception("seed_rules_failed")
        out["rules_error"] = str(exc)
    try:
        inv = await run_ml(ml.model_inventory)
        async with get_sessionmaker()() as s:
            out["models_added"] = await models_service.sync_inventory(s, list(inv))
    except Exception as exc:  # noqa: BLE001
        log.exception("model_sync_failed")
        out["models_error"] = str(exc)
    try:
        from app.pipeline.model_cache import model_sync

        reloaded = await model_sync.check(force=True)  # align loaded models with registry activations
        if reloaded:
            out["models_reloaded"] = reloaded
    except Exception as exc:  # noqa: BLE001
        log.exception("model_sync_failed")
        out["model_sync_error"] = str(exc)
    log.info("ml_bootstrap", **{k: str(v) for k, v in out.items()})
    return out


async def warmup_ml() -> float | None:
    """Call `intellidoc_ml.service.warmup()` (optional, outside the Protocol) in a thread. Non-fatal."""

    try:
        from intellidoc_ml import service as ml_service_mod
    except Exception as exc:  # noqa: BLE001
        log.warning("ml_warmup_skipped", reason=f"import failed: {exc}")
        return None
    fn = getattr(ml_service_mod, "warmup", None)
    if not callable(fn):
        log.info("ml_warmup_skipped", reason="no warmup()")
        return None
    return await _timed_warmup("full", fn)


async def _timed_warmup(scope: str, fn: object) -> float | None:
    import time

    from app.core.ml import warm_state

    warm_state.update(warming=True, scope=scope, error=None)
    t0 = time.perf_counter()
    try:
        await run_ml(fn)  # type: ignore[arg-type]
    except Exception as exc:  # noqa: BLE001
        warm_state.update(warming=False, error=str(exc)[:300])
        log.warning("ml_warmup_failed", scope=scope, error=str(exc), seconds=round(time.perf_counter() - t0, 1))
        return None
    secs = round(time.perf_counter() - t0, 1)
    warm_state.update(warm=True, warming=False, seconds=secs)
    log.info("ml_warmup_done", scope=scope, seconds=secs)
    return secs


async def warmup_api_ml() -> float | None:
    """API process: pre-load only what request handlers need (the embedding encoder for search/chat).
    Started as a background task from the lifespan, so startup and /health stay fast. The ML encoder's lazy
    load is guarded by a module-level threading.Lock, so a request arriving mid-warmup waits instead of
    loading the model a second time."""
    try:
        ml = await run_ml(get_ml)
    except MLNotAvailable as exc:
        log.warning("ml_warmup_skipped", reason=str(exc))
        return None
    return await _timed_warmup("api-embeddings", lambda: ml.embed(["warmup"]))
