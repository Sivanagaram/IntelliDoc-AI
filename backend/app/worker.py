"""Pipeline worker entrypoint: `python -m app.worker`."""
from __future__ import annotations

import asyncio
import signal

import structlog

from app.core import models_all  # noqa: F401
from app.core.config import check_security_config, get_settings, load_env_file_into_environ
from app.core.db import dispose_engine
from app.core.logging import setup_logging
from app.core.metrics import start_worker_exporter
from app.core.startup import bootstrap_ml_data, warmup_ml
from app.modules.audit.service import register_subscribers
from app.pipeline.orchestrator import worker_loop

log = structlog.get_logger("worker")


async def main() -> None:
    load_env_file_into_environ()
    setup_logging()
    # refuse to start a non-dev deployment with the default / a short JWT secret (raises InsecureConfigError)
    check_security_config(get_settings(), warn=lambda m: log.warning("insecure_jwt_secret", detail=m))
    register_subscribers()
    s = get_settings()
    try:
        if start_worker_exporter(s.worker_metrics_port, s.worker_metrics_host):
            log.info("worker_metrics_exporter", host=s.worker_metrics_host, port=s.worker_metrics_port)
    except OSError as exc:  # port in use etc.: metrics are optional
        log.warning("worker_metrics_exporter_failed", port=s.worker_metrics_port, error=str(exc))
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    sigs = [signal.SIGINT, signal.SIGTERM] + ([signal.SIGBREAK] if hasattr(signal, "SIGBREAK") else [])
    for sig in sigs:
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):  # Windows
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))
    await bootstrap_ml_data()
    if get_settings().ml_backend == "real" and not stop.is_set():
        await warmup_ml()
    try:
        await worker_loop(stop)
    finally:
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())
