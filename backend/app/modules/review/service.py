"""Review corrections (training feedback) + exports."""
from __future__ import annotations

import json
import secrets
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events import Event, publish
from app.core.repository import TenantScopedRepository
from app.core.security import utcnow
from app.core.storage import get_storage
from app.modules.review.models import ReviewCorrection


class CorrectionRepo(TenantScopedRepository[ReviewCorrection]):
    model = ReviewCorrection


async def record(s: AsyncSession, org_id: UUID, document_id: UUID, target_type: str, target_id: UUID | None,
                 old_value: Any, new_value: Any, reviewer_id: UUID | None) -> None:
    CorrectionRepo(s, org_id).add(ReviewCorrection(
        org_id=org_id, document_id=document_id, target_type=target_type, target_id=target_id,
        old_value=jsonable_encoder(old_value), new_value=jsonable_encoder(new_value), reviewer_id=reviewer_id))
    await publish(Event("review.correction_saved", str(org_id), {"document_id": str(document_id),
                                                                  "target_type": target_type}))


def export_key(org_id: UUID, export_id: str) -> str:
    return f"exports/{org_id}/{export_id}.jsonl"


async def create_export(s: AsyncSession, org_id: UUID, target_types: list[str],
                        since: datetime | None) -> dict[str, Any]:
    repo = CorrectionRepo(s, org_id)
    stmt = repo.select().where(ReviewCorrection.target_type.in_(target_types))
    if since:
        stmt = stmt.where(ReviewCorrection.created_at >= since)
    rows = list((await s.execute(stmt.order_by(ReviewCorrection.created_at))).scalars())
    export_id = f"{utcnow().strftime('%Y%m%dT%H%M%S')}-{secrets.token_hex(4)}"
    counts: dict[str, int] = {t: 0 for t in target_types}
    lines = []
    for r in rows:
        counts[r.target_type] = counts.get(r.target_type, 0) + 1
        lines.append(json.dumps(jsonable_encoder({
            "id": r.id, "document_id": r.document_id, "target_type": r.target_type, "target_id": r.target_id,
            "old_value": r.old_value, "new_value": r.new_value, "reviewer_id": r.reviewer_id,
            "created_at": r.created_at})))
    get_storage().put(export_key(org_id, export_id), ("\n".join(lines) + ("\n" if lines else "")).encode())
    if rows:
        await s.execute(update(ReviewCorrection).where(ReviewCorrection.id.in_([r.id for r in rows]))
                        .values(exported_at=utcnow()))
    await s.commit()
    return {"export_id": export_id, "counts": counts, "download_url": f"/api/v1/review/exports/{export_id}"}


async def correction_count(s: AsyncSession, org_id: UUID) -> int:
    from sqlalchemy import func

    return int((await s.execute(select(func.count()).select_from(ReviewCorrection)
                                .where(ReviewCorrection.org_id == org_id))).scalar_one())
