"""FastAPI app factory. `uvicorn app.main:app` (set WORKER_EMBEDDED=true to run the pipeline worker in-process)."""
from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from app.core import (
    metrics,
    models_all,  # noqa: F401  (register all ORM models)
)
from app.core.config import check_security_config, get_settings, load_env_file_into_environ
from app.core.db import dispose_engine, get_sessionmaker
from app.core.errors import envelope, install_error_handlers, request_id_var
from app.core.logging import setup_logging
from app.core.module_registry import load_routers

log = structlog.get_logger("api")


def create_app(*, run_startup: bool = True) -> FastAPI:
    load_env_file_into_environ()  # backend/.env -> os.environ for the ML package (never overrides real env)
    settings = get_settings()
    setup_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        from app.modules.audit.service import register_subscribers

        # refuse to start a non-dev deployment with the default / a short JWT secret (raises InsecureConfigError)
        check_security_config(get_settings(), warn=lambda m: log.warning("insecure_jwt_secret", detail=m))
        register_subscribers()
        stop = asyncio.Event()
        worker_task: asyncio.Task[None] | None = None
        if run_startup:
            from app.core.startup import bootstrap_ml_data

            try:
                await bootstrap_ml_data()
            except Exception:  # noqa: BLE001
                log.exception("bootstrap_failed")
            if settings.ml_backend == "real":
                from app.core.startup import warmup_api_ml

                app.state.warmup_task = asyncio.create_task(warmup_api_ml(), name="ml-warmup")
            if settings.worker_embedded:
                from app.pipeline.orchestrator import worker_loop

                worker_task = asyncio.create_task(worker_loop(stop), name="embedded-worker")
                log.info("embedded_worker_enabled")
        yield
        stop.set()
        if worker_task is not None:
            try:
                await asyncio.wait_for(worker_task, timeout=30)
            except (TimeoutError, asyncio.CancelledError):
                worker_task.cancel()
        await dispose_engine()

    app = FastAPI(title=settings.app_name, version=settings.version, lifespan=lifespan,
                  openapi_url="/openapi.json", docs_url="/docs")
    install_error_handlers(app)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex
        token = request_id_var.set(rid)
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=rid)
        t0 = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:  # noqa: BLE001
            log.exception("unhandled_error", path=request.url.path)
            response = JSONResponse(envelope("INTERNAL", "Internal server error"), status_code=500)
        finally:
            request_id_var.reset(token)
        response.headers["X-Request-ID"] = rid
        elapsed = time.perf_counter() - t0
        route = request.scope.get("route")
        template = getattr(route, "path_format", None) or getattr(route, "path", None) or "<unmatched>"
        if request.url.path.startswith("/api/v1/") and not template.startswith("/api/v1"):
            template = "/api/v1" + template   # routers are mounted under /api/v1; keep the full template
        metrics.HTTP_REQUESTS.labels(request.method, template, str(response.status_code)).inc()
        metrics.HTTP_LATENCY.labels(request.method, template).observe(elapsed)
        if not request.url.path.startswith("/api/v1/health") and template != "/metrics":
            log.info("request", method=request.method, path=request.url.path, status=response.status_code,
                     ms=round((time.perf_counter() - t0) * 1000, 1))
        return response

    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                       allow_methods=["*"], allow_headers=["*"], expose_headers=["X-Request-ID", "Content-Disposition"])

    for router in load_routers():
        app.include_router(router, prefix="/api/v1")
    from app.modules.health.router import router as health_router

    app.include_router(health_router)  # also expose /health and /health/ready at the root

    @app.get("/metrics", include_in_schema=False)
    async def prometheus_metrics(request: Request) -> Response:
        s = get_settings()
        if not metrics.metrics_access_allowed(request.client.host if request.client else None,
                                              request.headers.get("authorization"), s.metrics_token):
            return JSONResponse(envelope("FORBIDDEN", "Metrics are restricted to localhost or METRICS_TOKEN"),
                                status_code=403)
        try:
            from app.pipeline.queue import queue

            async with get_sessionmaker()() as sess:
                metrics.QUEUE_DEPTH.set(await queue.depth(sess))
        except Exception:  # noqa: BLE001  (metrics must render even if the DB is down)
            log.warning("metrics_queue_depth_failed")
        body, ctype = metrics.render()
        return Response(content=body, media_type=ctype)

    return app


app = create_app()
