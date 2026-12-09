"""Process-wide accessor for the ML facade (`intellidoc_ml.contracts.MLService`)."""
from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from typing import Any, TypeVar

from app.core.config import get_settings

T = TypeVar("T")
_ml: Any = None
_lock = threading.Lock()
# warmup state reported by /health/ready (per process)
warm_state: dict[str, Any] = {"warm": False, "warming": False, "seconds": None, "error": None, "scope": None}


class MLNotAvailable(RuntimeError):
    pass


def get_ml() -> Any:
    global _ml
    if _ml is None:
        with _lock:
            if _ml is None:
                if get_settings().ml_backend != "real":
                    raise MLNotAvailable("ML backend disabled")
                try:
                    from intellidoc_ml.service import get_ml_service
                except Exception as exc:  # noqa: BLE001
                    raise MLNotAvailable(f"intellidoc_ml.service not importable: {exc}") from exc
                _ml = get_ml_service()
    return _ml


def set_ml(service: Any) -> None:
    global _ml
    _ml = service


async def run_ml(fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run a CPU-bound ML call in the default thread pool (duration recorded in intellidoc_ml_call_duration_seconds)."""
    from app.core.metrics import observe_ml

    return await asyncio.to_thread(observe_ml, fn, *args, **kwargs)
