"""Model registry reconciliation with ml.model_inventory() (stale active versions, pseudo-versions)."""
from __future__ import annotations

import uuid

from sqlalchemy import text


def _item(name: str, version: str, **kw: object) -> dict[str, object]:
    return {"name": name, "task": "ner", "version": version, "framework": "spacy", **kw}


async def _rows(name: str) -> list[tuple[str, bool]]:
    from app.core.db import get_sessionmaker

    async with get_sessionmaker()() as s:
        return [tuple(r) for r in (await s.execute(text(
            "SELECT version, is_active FROM ml_models WHERE name = :n ORDER BY version"), {"n": name})).all()]


async def _sync(inv: list[dict[str, object]]) -> int:
    from app.core.db import get_sessionmaker
    from app.modules.models_registry import service

    async with get_sessionmaker()() as s:
        return await service.sync_inventory(s, inv)


async def test_not_installed_then_installed_activates_real_version(app):
    name = f"en_core_web_sm-{uuid.uuid4().hex[:6]}"
    # 1st start: spaCy model missing -> ML reports a pseudo-version; it must not be registered/activated
    assert await _sync([_item(name, "not-installed")]) == 0
    assert await _rows(name) == []
    # 2nd start: model installed -> 3.8.0 registered and active
    assert await _sync([_item(name, "3.8.0")]) == 1
    assert await _rows(name) == [("3.8.0", True)]


async def test_legacy_pseudo_row_active_is_pruned_and_replaced(app):
    """Exact live-DB state: 'not-installed' active + '3.8.0' inactive (from the old sync logic)."""
    from app.core.db import get_sessionmaker

    name = f"en_core_web_sm-{uuid.uuid4().hex[:6]}"
    async with get_sessionmaker()() as s:
        await s.execute(text(
            "INSERT INTO ml_models (name, task, version, framework, artifact_uri, is_active) VALUES "
            "(:n, 'ner', 'not-installed', 'spacy', 'x', true), (:n, 'ner', '3.8.0', 'spacy', 'x', false)"),
            {"n": name})
        await s.commit()
    assert await _sync([_item(name, "3.8.0")]) == 0
    assert await _rows(name) == [("3.8.0", True)]


async def test_stale_active_version_replaced_but_manual_activation_kept(app):
    name = f"doc-clf-{uuid.uuid4().hex[:6]}"
    inv2 = [_item(name, "1.0.0"), _item(name, "2.0.0", is_active=True)]
    await _sync([_item(name, "1.0.0")])
    assert await _rows(name) == [("1.0.0", True)]
    # ML now reports both versions; 1.0.0 is still reported, so the current activation is kept
    await _sync(inv2)
    assert await _rows(name) == [("1.0.0", True), ("2.0.0", False)]
    # admin activates 2.0.0 manually -> kept across syncs while it is reported
    from app.core.db import get_sessionmaker
    from app.modules.models_registry import service

    async with get_sessionmaker()() as s:
        mid = (await s.execute(text("SELECT id FROM ml_models WHERE name=:n AND version='2.0.0'"),
                               {"n": name})).scalar_one()
        await service.activate(s, mid, None)  # type: ignore[arg-type]
    await _sync(inv2)
    assert await _rows(name) == [("1.0.0", False), ("2.0.0", True)]
    # ML stops reporting 2.0.0 (only 3.0.0 loaded now) -> stale active replaced by the loaded version
    await _sync([_item(name, "3.0.0")])
    assert await _rows(name) == [("1.0.0", False), ("2.0.0", False), ("3.0.0", True)]


async def test_pseudo_versions_and_bad_items_are_skipped(app):
    name = f"m-{uuid.uuid4().hex[:6]}"
    inv = [_item(name, v) for v in ("missing", "unavailable", "", "N/A", "not-loaded")]
    inv += [{"task": "ner", "version": "1.0"}, _item(name, "1.2.3")]
    assert await _sync(inv) == 1
    assert await _rows(name) == [("1.2.3", True)]
