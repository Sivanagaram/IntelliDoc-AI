"""ml_models registry synced from ml.model_inventory()."""
from __future__ import annotations

import json
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.enums import ModelTask
from app.core.errors import AppError, Conflict, NotFound
from app.core.events import Event, publish
from app.core.ml import MLNotAvailable, get_ml, run_ml
from app.core.security import utcnow
from app.modules.models_registry.models import MLModel

log = structlog.get_logger("models_registry")


# Placeholder versions the ML layer may report when a model is not available. They are never registered.
PSEUDO_VERSIONS = {"", "not-installed", "not_installed", "notinstalled", "missing", "unavailable", "none", "null",
                   "unknown", "n/a", "na", "error", "disabled"}


def is_pseudo_version(version: Any) -> bool:
    v = str(version if version is not None else "").strip().lower()
    return v in PSEUDO_VERSIONS or v.startswith("not-") or v.startswith("not ")


async def sync_inventory(s: AsyncSession, inventory: list[dict[str, Any]], *, prune_pseudo: bool = True) -> int:
    """Upsert `ml.model_inventory()` into ml_models and reconcile the active version per model name.

    - Items with an unknown task or a pseudo-version ("not-installed", ...) are skipped with a warning.
    - Rows with pseudo-versions left over from earlier syncs are deleted (`prune_pseudo`).
    - If the active row's version is still reported by ML, it is kept (preserves a manual admin activation).
      Otherwise it is deactivated and the version ML reports (flagged `is_active`/`active`, else the last one
      listed for that name) is activated, because that is the version actually loaded in the process.
    Returns the number of rows inserted.
    """
    added = 0
    reported: dict[str, list[dict[str, Any]]] = {}
    for item in inventory:
        name = str(item.get("name") or "").strip()
        task = str(item.get("task", ""))
        version = item.get("version")
        if not name:
            log.warning("model_inventory_missing_name", item=str(item)[:200])
            continue
        if task not in ModelTask.__members__:
            log.warning("model_inventory_unknown_task", name=name, task=task)
            continue
        if is_pseudo_version(version):
            log.warning("model_inventory_pseudo_version_skipped", name=name, version=str(version))
            continue
        version = str(version)
        reported.setdefault(name, []).append({**item, "version": version})
        existing = (await s.execute(
            select(MLModel).where(MLModel.name == name, MLModel.version == version))).scalar_one_or_none()
        if existing is None:
            try:
                async with s.begin_nested():
                    s.add(MLModel(name=name, task=task, version=version,
                                  framework=str(item.get("framework", "unknown")),
                                  artifact_uri=str(item.get("artifact_uri") or f"models/{name}/{version}/"),
                                  metrics=dict(item.get("metrics") or {}),
                                  training_data=dict(item.get("training_data") or {}), is_active=False))
                added += 1
            except Exception as exc:  # noqa: BLE001  (e.g. DB enum not migrated yet)
                log.warning("model_inventory_insert_failed", name=name, task=task, error=str(exc)[:200])
                reported[name].pop()
        else:
            existing.metrics = dict(item.get("metrics") or existing.metrics or {})
    await s.flush()

    if prune_pseudo:
        rows = list((await s.execute(select(MLModel))).scalars())
        for m in rows:
            if is_pseudo_version(m.version):
                log.warning("model_registry_pruned_pseudo_version", name=m.name, version=m.version)
                await s.delete(m)
        await s.flush()

    for name, items in reported.items():
        if not items:
            continue
        versions = {i["version"] for i in items}
        active = (await s.execute(select(MLModel).where(MLModel.name == name, MLModel.is_active))).scalar_one_or_none()
        if active is not None and active.version in versions:
            continue  # still loaded: keep (also preserves a manual activation of a reported version)
        pick = next((i for i in items if i.get("is_active") or i.get("active")), items[-1])
        target = (await s.execute(
            select(MLModel).where(MLModel.name == name, MLModel.version == pick["version"]))).scalar_one_or_none()
        if target is None:
            continue
        if active is not None:
            log.info("model_registry_reactivated", name=name, old_version=active.version, new_version=target.version)
            active.is_active = False
            await s.flush()
        target.is_active = True
        target.activated_at = utcnow()
        target.activated_by = None
        await s.flush()
    await s.commit()
    return added


async def list_models(s: AsyncSession, task: str | None) -> list[MLModel]:
    stmt = select(MLModel).order_by(MLModel.name, MLModel.created_at.desc())
    if task:
        stmt = stmt.where(MLModel.task == task)
    return list((await s.execute(stmt)).scalars())


async def activate(s: AsyncSession, model_id: UUID, user_id: UUID | None, ml: Any | None = None) -> MLModel:
    """Activate a registry version and hot-reload it in this process (`ml.reload_model`, MLService v1.1).

    The registry change and the reload are atomic from the admin's point of view: if the reload fails the
    transaction is rolled back (the previous version stays active) and 409 MODEL_RELOAD_FAILED is raised.
    Workers pick the change up via ModelSync (registry check before each job claim); a Postgres
    NOTIFY `models_activated` is also emitted for external listeners."""
    m = (await s.execute(select(MLModel).where(MLModel.id == model_id))).scalar_one_or_none()
    if m is None:
        raise NotFound("Model not found", code="MODEL_NOT_FOUND")
    name, version = m.name, m.version
    await s.execute(update(MLModel).where(MLModel.name == name, MLModel.is_active).values(is_active=False))
    await s.flush()
    m.is_active = True
    m.activated_by = user_id
    m.activated_at = utcnow()
    await s.flush()
    if ml is None:
        try:
            ml = get_ml()
        except MLNotAvailable as exc:
            await s.rollback()
            raise AppError("ML service unavailable; cannot load the model", code="ML_UNAVAILABLE",
                           status_code=503) from exc
    reload_fn = getattr(ml, "reload_model", None)
    if callable(reload_fn):
        try:
            await run_ml(reload_fn, name, version)
        except Exception as exc:  # noqa: BLE001
            await s.rollback()
            log.error("model_activation_reload_failed", name=name, version=version, error=str(exc))
            raise Conflict(f"Model {name} {version} could not be loaded; activation rolled back",
                           code="MODEL_RELOAD_FAILED",
                           details={"name": name, "version": version, "error": str(exc)[:500]}) from exc
    else:
        log.warning("ml_has_no_reload_model", name=name, version=version)
    await s.execute(text("SELECT pg_notify('models_activated', :p)"),
                    {"p": json.dumps({"name": name, "version": version, "model_id": str(m.id)})})
    await s.commit()
    await s.refresh(m)
    from app.pipeline.model_cache import model_sync

    model_sync.mark_applied(name, version)
    await publish(Event("models.activated", None, {"model_id": str(m.id), "name": name, "version": version}))
    return m
