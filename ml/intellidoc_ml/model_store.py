"""Active-version bookkeeping for the hot-reloadable trained models.

Resolution order for a model's active version:
  1. runtime selection via ``set_active()`` (what ``MLService.reload_model`` uses)
  2. env var (``ML_CLASSIFIER_VERSION`` / ``ML_ANOMALY_VERSION`` / ``ML_CLAUSE_RISK_VERSION``)
  3. ``<ML_DATA_DIR>/models/<name>/ACTIVE`` file (written by training scripts that pick a default)
  4. the module's built-in default version, if its artefact exists
  5. the newest version directory that has a complete artefact
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

from intellidoc_ml.config import get_settings

REQUIRED_FILES: dict[str, tuple[tuple[str, ...], ...]] = {
    # any one of the alternatives (tuple of files that must all exist)
    "doc-classifier": (("model.joblib",), ("model.pt",)),
    "anomaly-iforest": (("invoice.joblib", "purchase_order.joblib", "bank_statement.joblib"),),
    "clause-risk": (("head.pt", "thresholds.json"),),
}
DEFAULT_VERSION = {"doc-classifier": "1.0.0", "anomaly-iforest": "1.0.0", "clause-risk": "1.0.0"}
ENV_VAR = {
    "doc-classifier": "ML_CLASSIFIER_VERSION",
    "anomaly-iforest": "ML_ANOMALY_VERSION",
    "clause-risk": "ML_CLAUSE_RISK_VERSION",
}
RELOADABLE: tuple[str, ...] = tuple(REQUIRED_FILES)

_lock = threading.Lock()
_runtime: dict[str, str] = {}


def model_root(name: str) -> Path:
    return get_settings().models_dir / name


def version_dir(name: str, version: str) -> Path:
    if name not in REQUIRED_FILES:
        raise ValueError(f"unknown model {name!r}; reloadable models: {', '.join(RELOADABLE)}")
    if not version or "/" in version or "\\" in version or version in {".", ".."}:
        raise ValueError(f"invalid version {version!r}")
    return model_root(name) / version


def is_complete(name: str, d: Path) -> bool:
    return any(all((d / f).exists() for f in alt) for alt in REQUIRED_FILES[name])


def require_artefact(name: str, version: str) -> Path:
    d = version_dir(name, version)
    if not is_complete(name, d):
        raise ValueError(f"artefact for {name} {version} not found or incomplete at {d}")
    return d


def _version_key(p: Path) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in p.name.split("."))
    except ValueError:
        return (-1,)


def available_versions(name: str) -> list[str]:
    root = model_root(name)
    if not root.exists():
        return []
    return [p.name for p in sorted(root.iterdir(), key=_version_key) if p.is_dir() and is_complete(name, p)]


def active_version(name: str) -> str:
    """The version that should be served now (may not exist yet -> caller trains the default)."""
    with _lock:
        if name in _runtime:
            return _runtime[name]
    env = os.environ.get(ENV_VAR[name], "").strip() or (
        get_settings().classifier_version if name == "doc-classifier" else None
    )
    if env:
        return env
    marker = model_root(name) / "ACTIVE"
    if marker.exists():
        v = marker.read_text(encoding="utf-8").strip()
        if v and is_complete(name, model_root(name) / v):
            return v
    default = DEFAULT_VERSION[name]
    if is_complete(name, model_root(name) / default):
        return default
    versions = available_versions(name)
    return versions[-1] if versions else default


def set_active(name: str, version: str) -> None:
    with _lock:
        _runtime[name] = version


def clear_runtime(name: str | None = None) -> None:
    with _lock:
        if name is None:
            _runtime.clear()
        else:
            _runtime.pop(name, None)
