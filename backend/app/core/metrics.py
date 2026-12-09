"""Prometheus metrics (prometheus-client, default registry).

API process: scraped at GET /metrics (localhost-only by default, or `Authorization: Bearer $METRICS_TOKEN`).
Worker process: its own HTTP exporter on WORKER_METRICS_PORT (0 disables).
"""
from __future__ import annotations

import hmac
import time
from collections.abc import Callable
from typing import Any, TypeVar

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

T = TypeVar("T")

HTTP_REQUESTS = Counter("intellidoc_http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_LATENCY = Histogram("intellidoc_http_request_duration_seconds", "HTTP request latency", ["method", "route"],
                         buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60))
STAGE_DURATION = Histogram("intellidoc_pipeline_stage_duration_seconds", "Pipeline stage duration",
                           ["stage", "status"], buckets=(0.05, 0.1, 0.5, 1, 2, 5, 10, 30, 60, 120, 300, 600))
JOB_OUTCOMES = Counter("intellidoc_pipeline_jobs_total", "Pipeline job outcomes", ["outcome"])
QUEUE_DEPTH = Gauge("intellidoc_queue_depth", "Queued processing jobs (all orgs)")
ML_CALL_DURATION = Histogram("intellidoc_ml_call_duration_seconds", "MLService call duration", ["fn"],
                             buckets=(0.005, 0.01, 0.05, 0.1, 0.5, 1, 2, 5, 10, 30, 60, 120))
LLM_CALLS = Counter("intellidoc_llm_calls_total", "LLM calls (audit-logged)", ["provider", "purpose"])
DOCUMENTS_PURGED = Counter("intellidoc_documents_purged_total", "Documents hard-deleted by retention")

# Bounded label set for ML call names (avoid label explosion from lambdas / arbitrary callables).
_ML_FNS = {"preprocess", "ocr_page", "classify", "extract_entities", "extract_fields", "field_schemas", "chunk",
           "embed", "index_add", "index_remove", "index_search", "assess_risk", "risk_features", "validate_rule",
           "default_risk_rules", "summarize", "answer", "answer_stream", "explain_finding", "redact",
           "resolve_provider", "model_inventory", "reload_model", "warmup"}


def ml_fn_label(fn: Callable[..., Any]) -> str:
    name = getattr(fn, "__name__", "") or ""
    return name if name in _ML_FNS else "other"


def observe_ml(fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    t0 = time.perf_counter()
    try:
        return fn(*args, **kwargs)
    finally:
        ML_CALL_DURATION.labels(ml_fn_label(fn)).observe(time.perf_counter() - t0)


def render() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST


LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}


def metrics_access_allowed(client_host: str | None, authorization: str | None, token: str | None) -> bool:
    """With METRICS_TOKEN set: require `Bearer <token>` (constant-time compare). Otherwise loopback clients only."""
    if token:
        if not authorization or not authorization.lower().startswith("bearer "):
            return False
        return hmac.compare_digest(authorization[7:].strip(), token)
    return (client_host or "") in LOCAL_HOSTS


def start_worker_exporter(port: int, host: str = "127.0.0.1") -> bool:
    if port <= 0:
        return False
    from prometheus_client import start_http_server

    start_http_server(port, addr=host)
    return True
