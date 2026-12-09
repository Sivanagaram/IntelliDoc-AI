"""AuditWriter implementation. Rows are append-only (DB trigger)."""
from __future__ import annotations

import ipaddress
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_sessionmaker
from app.core.events import Event, subscribe
from app.modules.audit.models import AuditLog


def _clean_ip(ip: str | None) -> str | None:
    if not ip:
        return None
    try:
        return str(ipaddress.ip_address(ip))
    except ValueError:
        return None


async def log(s: AsyncSession, org_id: UUID, action: str, *, actor_id: UUID | None = None,
              target_type: str | None = None, target_id: UUID | None = None,
              metadata: dict[str, Any] | None = None, ip: str | None = None) -> None:
    s.add(AuditLog(org_id=org_id, actor_user_id=actor_id, action=action, target_type=target_type,
                   target_id=target_id, metadata_=metadata or {}, ip_address=_clean_ip(ip)))


async def _on_document_completed(ev: Event) -> None:
    if not ev.org_id:
        return
    async with get_sessionmaker()() as s:
        await log(s, UUID(ev.org_id), "document.processed", target_type="document",
                  target_id=UUID(ev.payload["document_id"]), metadata={"status": ev.payload.get("status")})
        await s.commit()


async def _on_finding_status(ev: Event) -> None:
    if not ev.org_id:
        return
    async with get_sessionmaker()() as s:
        await log(s, UUID(ev.org_id), f"risk.finding.{ev.payload.get('status')}",
                  actor_id=UUID(ev.payload["actor_id"]) if ev.payload.get("actor_id") else None,
                  target_type="risk_finding", target_id=UUID(ev.payload["finding_id"]),
                  metadata={"note": ev.payload.get("note")})
        await s.commit()


def register_subscribers() -> None:
    subscribe("document.completed", _on_document_completed)
    subscribe("risk.finding_status_changed", _on_finding_status)
