"""LLM provider protocol, response type and a shared retry helper."""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

log = logging.getLogger(__name__)
T = TypeVar("T")


@dataclass(frozen=True)
class Message:
    role: str  # system | user | assistant
    content: str


@dataclass(frozen=True)
class LLMResponse:
    text: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None


class ProviderError(RuntimeError):
    """Raised when a provider call fails after retries (or is not retryable)."""


class LLMProvider(Protocol):
    name: str
    model: str

    def complete(
        self, messages: Sequence[Message], *, temperature: float = 0.2, max_tokens: int = 1024, json_mode: bool = False
    ) -> LLMResponse: ...

    def stream(
        self, messages: Sequence[Message], *, temperature: float = 0.2, max_tokens: int = 1024
    ) -> Iterator[str]: ...


def _status(exc: BaseException) -> int | None:
    for attr in ("status_code", "code", "status"):
        v = getattr(exc, attr, None)
        if isinstance(v, int):
            return v
    resp = getattr(exc, "response", None)
    v = getattr(resp, "status_code", None)
    return v if isinstance(v, int) else None


def is_retryable(exc: BaseException) -> bool:
    status = _status(exc)
    if status is not None:
        return status == 429 or status >= 500
    name = type(exc).__name__.lower()
    return any(s in name for s in ("timeout", "connection", "unavailable", "ratelimit", "servererror"))


def with_retries(fn: Callable[[], T], attempts: int, base_delay: float = 1.0) -> T:
    last: BaseException | None = None
    for i in range(max(1, attempts)):
        try:
            return fn()
        except Exception as exc:  # provider SDK exceptions vary
            last = exc
            if not is_retryable(exc) or i == attempts - 1:
                break
            delay = base_delay * (2**i) + random.uniform(0, 0.25)
            log.warning("LLM call failed (%s), retrying in %.1fs", exc, delay)
            time.sleep(delay)
    raise ProviderError(str(last)) from last


def split_system(messages: Sequence[Message]) -> tuple[str, list[Message]]:
    system = "\n\n".join(m.content for m in messages if m.role == "system")
    return system, [m for m in messages if m.role != "system"]


def usage_int(v: Any) -> int | None:
    return int(v) if isinstance(v, int | float) else None
