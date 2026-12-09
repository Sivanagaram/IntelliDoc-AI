"""Dashboard aggregates. Every number is a SQL aggregate over the org's data (no hardcoded values)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.enums import DocType, RiskLevel
from app.core.db import get_session
from app.core.schemas import Schema
from app.core.security import CurrentUser, require_role

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


class Overview(Schema):
    documents_total: int
    processed_today: int
    needs_review: int
    failed: int
    avg_risk_score: float | None
    by_type: dict[str, int]
    by_risk: dict[str, int]


class TrendBucket(Schema):
    t: datetime
    low: int
    medium: int
    high: int
    critical: int


class RiskTrend(Schema):
    buckets: list[TrendBucket]


class TopFinding(Schema):
    code: str
    title: str
    count: int
    severity: RiskLevel


class TopFindings(Schema):
    items: list[TopFinding]


class StageLatency(Schema):
    stage: str
    p50_ms: float | None
    p95_ms: float | None


class PipelineHealth(Schema):
    queue_depth: int
    failed_24h: int
    stage_latency: list[StageLatency]


def _range(from_: datetime | None, to: datetime | None) -> tuple[datetime | None, datetime | None]:
    return from_, to


@router.get("/overview", response_model=Overview)
async def overview(from_: datetime | None = Query(None, alias="from"), to: datetime | None = None,
                   user: CurrentUser = Depends(require_role("viewer")),
                   s: AsyncSession = Depends(get_session)) -> Overview:
    params = {"o": user.org_id, "from": from_, "to": to}
    where = ("org_id = :o AND deleted_at IS NULL AND (CAST(:from AS timestamptz) IS NULL OR created_at >= :from) "
             "AND (CAST(:to AS timestamptz) IS NULL OR created_at <= :to)")
    row = (await s.execute(text(f"""
        SELECT count(*) AS total,
               count(*) FILTER (WHERE processed_at >= date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC')
                   AS processed_today,
               count(*) FILTER (WHERE status = 'needs_review') AS needs_review,
               count(*) FILTER (WHERE status = 'failed') AS failed,
               avg(risk_score)::float8 AS avg_risk
          FROM documents WHERE {where}"""), params)).mappings().one()
    by_type = {dt.value: 0 for dt in DocType}
    for dt, n in (await s.execute(text(f"SELECT doc_type::text, count(*) FROM documents WHERE {where} "
                                       "AND doc_type IS NOT NULL GROUP BY 1"), params)).all():
        by_type[dt] = int(n)
    by_risk = {lv.value: 0 for lv in RiskLevel}
    for lv, n in (await s.execute(text(f"SELECT risk_level::text, count(*) FROM documents WHERE {where} "
                                       "AND risk_level IS NOT NULL GROUP BY 1"), params)).all():
        by_risk[lv] = int(n)
    return Overview(documents_total=int(row["total"]), processed_today=int(row["processed_today"]),
                    needs_review=int(row["needs_review"]), failed=int(row["failed"]),
                    avg_risk_score=round(row["avg_risk"], 2) if row["avg_risk"] is not None else None,
                    by_type=by_type, by_risk=by_risk)


@router.get("/risk-trend", response_model=RiskTrend)
async def risk_trend(from_: datetime | None = Query(None, alias="from"), to: datetime | None = None,
                     bucket: Literal["day", "week", "month"] = "day",
                     user: CurrentUser = Depends(require_role("viewer")),
                     s: AsyncSession = Depends(get_session)) -> RiskTrend:
    end = to or datetime.now(UTC)
    start = from_ or end - timedelta(days=30)
    rows = (await s.execute(text("""
        WITH series AS (
            SELECT generate_series(date_trunc(:b, CAST(:start AS timestamptz) AT TIME ZONE 'UTC'),
                                   date_trunc(:b, CAST(:end AS timestamptz) AT TIME ZONE 'UTC'),
                                   CAST('1 ' || :b AS interval)) AS t),
        docs AS (
            SELECT date_trunc(:b, created_at AT TIME ZONE 'UTC') AS t, risk_level::text AS lv
              FROM documents
             WHERE org_id = :o AND deleted_at IS NULL AND risk_level IS NOT NULL
               AND created_at >= :start AND created_at <= :end)
        SELECT series.t AT TIME ZONE 'UTC' AS t,
               count(docs.lv) FILTER (WHERE docs.lv = 'low') AS low,
               count(docs.lv) FILTER (WHERE docs.lv = 'medium') AS medium,
               count(docs.lv) FILTER (WHERE docs.lv = 'high') AS high,
               count(docs.lv) FILTER (WHERE docs.lv = 'critical') AS critical
          FROM series LEFT JOIN docs ON docs.t = series.t
         GROUP BY series.t ORDER BY series.t"""),
        {"o": user.org_id, "b": bucket, "start": start, "end": end})).mappings()
    return RiskTrend(buckets=[TrendBucket(t=r["t"], low=r["low"], medium=r["medium"], high=r["high"],
                                          critical=r["critical"]) for r in rows])


@router.get("/top-findings", response_model=TopFindings)
async def top_findings(limit: int = Query(10, ge=1, le=100), user: CurrentUser = Depends(require_role("viewer")),
                       s: AsyncSession = Depends(get_session)) -> TopFindings:
    rows = (await s.execute(text("""
        SELECT f.code, min(f.title) AS title, count(*) AS count,
               (array_agg(f.severity::text ORDER BY array_position(ARRAY['critical','high','medium','low'],
                                                                   f.severity::text)))[1] AS severity
          FROM risk_findings f
          JOIN risk_assessments a ON a.id = f.assessment_id AND a.is_current
          JOIN documents d ON d.id = f.document_id
         WHERE f.org_id = :o AND d.org_id = :o AND d.deleted_at IS NULL AND f.status <> 'dismissed'
         GROUP BY f.code ORDER BY count(*) DESC, f.code LIMIT :n"""), {"o": user.org_id, "n": limit})).mappings()
    return TopFindings(items=[TopFinding(code=r["code"], title=r["title"], count=r["count"],
                                         severity=r["severity"]) for r in rows])


@router.get("/pipeline-health", response_model=PipelineHealth)
async def pipeline_health(user: CurrentUser = Depends(require_role("admin")),
                          s: AsyncSession = Depends(get_session)) -> PipelineHealth:
    row = (await s.execute(text("""
        SELECT count(*) FILTER (WHERE status = 'queued') AS queue_depth,
               count(*) FILTER (WHERE status = 'failed' AND finished_at >= now() - interval '24 hours') AS failed_24h
          FROM processing_jobs WHERE org_id = :o"""), {"o": user.org_id})).mappings().one()
    lat = (await s.execute(text("""
        SELECT s.stage::text AS stage,
               percentile_cont(0.5)  WITHIN GROUP (ORDER BY (s.metrics->>'duration_ms')::float8) AS p50_ms,
               percentile_cont(0.95) WITHIN GROUP (ORDER BY (s.metrics->>'duration_ms')::float8) AS p95_ms
          FROM job_stage_runs s JOIN processing_jobs j ON j.id = s.job_id
         WHERE j.org_id = :o AND s.status = 'succeeded' AND s.finished_at >= now() - interval '7 days'
           AND s.metrics ? 'duration_ms'
         GROUP BY s.stage ORDER BY s.stage"""), {"o": user.org_id})).mappings()
    return PipelineHealth(queue_depth=int(row["queue_depth"]), failed_24h=int(row["failed_24h"]),
                          stage_latency=[StageLatency(stage=r["stage"], p50_ms=r["p50_ms"], p95_ms=r["p95_ms"])
                                         for r in lat])
