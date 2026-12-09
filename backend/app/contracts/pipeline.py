"""PipelineStage protocol + StageContext / StageResult."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


@dataclass
class StageContext:
    job_id: UUID
    org_id: UUID
    document_id: UUID
    session: AsyncSession
    storage: Any                         # app.core.storage.StorageBackend
    ml: Any                              # intellidoc_ml.contracts.MLService
    org_settings: dict[str, Any]
    progress: Callable[[int, str], Awaitable[None]]
    scratch: dict[str, Any] = field(default_factory=dict)   # in-job handoff between stages (same worker)


@dataclass
class StageResult:
    metrics: dict[str, Any] = field(default_factory=dict)
    model_versions: dict[str, str] = field(default_factory=dict)
    message: str | None = None


class StageError(Exception):
    """A non-retryable stage failure (bad input). Other exceptions are retried with backoff."""


class PipelineStage(Protocol):
    key: str
    depends_on: tuple[str, ...]

    async def run(self, ctx: StageContext) -> StageResult: ...
