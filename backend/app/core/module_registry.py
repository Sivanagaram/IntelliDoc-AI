"""MODULES: (router import path, prefix). Routers are mounted under /api/v1 by main.py."""
from __future__ import annotations

import importlib
from typing import Any

MODULES: list[str] = [
    "app.modules.health.router",
    "app.modules.auth.router",
    "app.modules.users.router",
    "app.modules.audit.router",
    "app.modules.documents.router",
    "app.modules.ocr.router",
    "app.modules.jobs.router",
    "app.modules.extraction.router",
    "app.modules.review.router",
    "app.modules.risk.router",
    "app.modules.search.router",
    "app.modules.models_registry.router",
    "app.modules.genai.router",
    "app.modules.dashboard.router",
]


def load_routers() -> list[Any]:
    return [importlib.import_module(path).router for path in MODULES]
