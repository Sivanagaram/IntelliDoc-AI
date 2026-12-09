"""Dev launcher: embedded Postgres (pgserver) or DATABASE_URL -> create DB -> alembic upgrade head ->
pipeline worker as a SEPARATE child process (`python -m app.worker`) + uvicorn on 127.0.0.1:8000.

Usage (from backend/):
  .venv/Scripts/python scripts/dev.py                    # API + separate worker process (default)
  .venv/Scripts/python scripts/dev.py --embedded-worker  # opt-in: worker loop inside the API process
  .venv/Scripts/python scripts/dev.py --no-worker        # API only
  .venv/Scripts/python scripts/dev.py --migrate-only
  .venv/Scripts/python scripts/dev.py --keep-db          # leave the embedded Postgres running on exit

The embedded Postgres (data/pg) is reused if already running, waited for (up to --db-ready-timeout s) if it is
doing crash recovery after an unclean stop, and shut down cleanly (pg_ctl stop -m fast) on exit unless it was
already running before dev.py started or --keep-db is given.
"""
from __future__ import annotations

import argparse
import atexit
import os
import signal
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
sys.path.insert(0, str(BACKEND))

_worker: subprocess.Popen[bytes] | None = None
_pg_to_stop: Path | None = None
_shutdown_done = False


def _shutdown() -> None:
    """Idempotent: stop the worker child, then the embedded Postgres we started."""
    global _shutdown_done, _pg_to_stop
    if _shutdown_done:
        return
    _shutdown_done = True
    _stop_worker()
    if _pg_to_stop is not None:
        from app.core.pgdev import stop_embedded_pg

        d, _pg_to_stop = _pg_to_stop, None
        try:
            stop_embedded_pg(d, log=lambda m: print(m, flush=True))
        except Exception as exc:  # noqa: BLE001
            print(f"[dev] failed to stop PostgreSQL cleanly: {exc}", flush=True)


def _stop_worker() -> None:
    global _worker
    w, _worker = _worker, None
    if w is None or w.poll() is not None:
        return
    print("[dev] stopping worker ...", flush=True)
    try:
        if sys.platform == "win32":
            w.send_signal(signal.CTRL_BREAK_EVENT)  # delivered to the child's own process group
        else:
            w.send_signal(signal.SIGINT)
        w.wait(timeout=20)
    except Exception:  # noqa: BLE001
        pass
    if w.poll() is None:
        w.terminate()
        try:
            w.wait(timeout=10)
        except subprocess.TimeoutExpired:
            w.kill()


def _start_worker(env: dict[str, str]) -> subprocess.Popen[bytes]:
    kwargs: dict[str, object] = {"cwd": str(BACKEND), "env": env}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    proc = subprocess.Popen([sys.executable, "-m", "app.worker"], **kwargs)  # type: ignore[call-overload]
    print(f"[dev] worker started as child process pid={proc.pid}", flush=True)
    return proc


def main() -> None:
    global _worker
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--db-name", default="intellidoc")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--embedded-worker", action="store_true", help="run the worker loop inside the API process")
    mode.add_argument("--no-worker", action="store_true", help="don't start any worker")
    ap.add_argument("--migrate-only", action="store_true")
    ap.add_argument("--keep-db", action="store_true", help="leave the embedded Postgres running on exit")
    ap.add_argument("--db-ready-timeout", type=float, default=180.0)
    ap.add_argument("--reload", action="store_true")
    args = ap.parse_args()

    global _pg_to_stop
    from app.core.config import load_env_file_into_environ
    from app.core.pgdev import ensure_database_sync, ensure_embedded_pg, run_migrations, with_database

    load_env_file_into_environ()  # backend/.env (e.g. DATABASE_URL, JWT_SECRET, GEMINI_API_KEY) for us + the worker
    atexit.register(_shutdown)
    if hasattr(signal, "SIGBREAK"):  # console close / CTRL_BREAK on Windows -> run cleanup via SystemExit
        signal.signal(signal.SIGBREAK, lambda *_: sys.exit(0))

    if os.environ.get("DATABASE_URL"):
        url = os.environ["DATABASE_URL"]
        print(f"[dev] using DATABASE_URL=...@{url.split('@')[-1]}")
    else:
        data_dir = REPO / "data" / "pg"
        print(f"[dev] embedded PostgreSQL (pgserver) in {data_dir} ...", flush=True)
        pg = ensure_embedded_pg(data_dir, ready_timeout=args.db_ready_timeout, log=lambda m: print(m, flush=True))
        if pg.started_by_us and not args.keep_db:
            _pg_to_stop = data_dir
        elif not pg.started_by_us:
            print("[dev] PostgreSQL was already running before dev.py; it will be left running on exit", flush=True)
        uri = pg.uri
        ensure_database_sync(uri, args.db_name)
        url = with_database(uri, args.db_name)
        os.environ["DATABASE_URL"] = url
        print(f"[dev] postgres ready: {url}", flush=True)
    print("[dev] alembic upgrade head", flush=True)
    run_migrations(url)
    if args.migrate_only:
        return

    os.environ.setdefault("LOG_JSON", "false")
    os.environ["WORKER_EMBEDDED"] = "true" if args.embedded_worker else "false"
    if not args.embedded_worker and not args.no_worker:
        _worker = _start_worker(dict(os.environ))

    import uvicorn

    worker_mode = "embedded" if args.embedded_worker else ("none" if args.no_worker else "child process")
    print(f"[dev] API on http://{args.host}:{args.port}/api/v1  (docs: /docs, worker: {worker_mode})", flush=True)
    try:
        uvicorn.run("app.main:app", host=args.host, port=args.port, reload=args.reload, app_dir=str(BACKEND),
                    log_level="info", timeout_keep_alive=30)
    except KeyboardInterrupt:
        pass
    finally:
        _shutdown()


if __name__ == "__main__":
    main()
