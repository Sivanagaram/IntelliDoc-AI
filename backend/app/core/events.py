"""In-process event bus. `publish` awaits subscribers; subscriber failures are logged, never raised."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import structlog

log = structlog.get_logger("events")


@dataclass(frozen=True)
class Event:
    type: str                       # e.g. "document.uploaded"
    org_id: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)


Handler = Callable[[Event], Awaitable[None]]
_subscribers: dict[str, list[Handler]] = defaultdict(list)


def subscribe(event_type: str, handler: Handler) -> None:
    if handler not in _subscribers[event_type]:
        _subscribers[event_type].append(handler)


def clear() -> None:
    _subscribers.clear()


async def publish(event: Event) -> None:
    for handler in list(_subscribers.get(event.type, [])) + list(_subscribers.get("*", [])):
        try:
            await handler(event)
        except Exception:  # noqa: BLE001
            log.exception("event_handler_failed", event_type=event.type)
