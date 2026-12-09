"""Embedded PostgreSQL helpers for dev/tests (pgserver). Not used when DATABASE_URL points at a real server.

`ensure_embedded_pg()` is the robust dev entry point:
  (a) reuses a postmaster that is already running for the data dir (valid postmaster.pid, live process,
      accepting connections), waiting for it if it is still in crash recovery;
  (b) otherwise starts one via pgserver and, if pgserver's hard-coded 10 s `pg_ctl -w start` times out
      (crash recovery after an unclean stop), polls readiness for up to `ready_timeout` seconds instead of
      crashing;
  (c) `stop_embedded_pg()` shuts it down cleanly with `pg_ctl stop -m fast`.
"""
from __future__ import annotations

import asyncio
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import asyncpg

LogFn = Callable[[str], None]


def start_pgserver(data_dir: Path, *, persistent: bool = True) -> Any:
    import pgserver  # imported lazily: optional at runtime

    data_dir.mkdir(parents=True, exist_ok=True)
    return pgserver.get_server(str(data_dir), cleanup_mode=None if persistent else "stop")


def with_database(uri: str, dbname: str, driver: str = "postgresql+asyncpg") -> str:
    parts = urlsplit(uri)
    return urlunsplit((driver, parts.netloc, "/" + dbname, parts.query, parts.fragment))


async def ensure_database(uri: str, dbname: str) -> None:
    admin = with_database(uri, "postgres", "postgresql")
    conn = await asyncpg.connect(admin)
    try:
        exists = await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", dbname)
        if not exists:
            await conn.execute(f'CREATE DATABASE "{dbname}"')
    finally:
        await conn.close()


def ensure_database_sync(uri: str, dbname: str) -> None:
    asyncio.run(ensure_database(uri, dbname))


def run_migrations(async_url: str) -> None:
    from alembic import command
    from alembic.config import Config

    backend_dir = Path(__file__).resolve().parents[2]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.attributes["url"] = async_url
    cfg.attributes["configure_logging"] = False
    command.upgrade(cfg, "head")


# --------------------------------------------------------------------------- robust embedded server management
@dataclass(frozen=True)
class PostmasterPid:
    pid: int
    data_dir: str
    port: int | None
    host: str
    status: str            # 'ready' | 'starting' | 'stopping' | '' (older formats)


@dataclass(frozen=True)
class EmbeddedPg:
    data_dir: Path
    host: str
    port: int
    started_by_us: bool    # False => it was already running before we were called (don't stop it on exit)

    @property
    def uri(self) -> str:
        return f"postgresql://postgres:@{self.host}:{self.port}/postgres"


def read_postmaster_pid(data_dir: Path) -> PostmasterPid | None:
    """Parse data_dir/postmaster.pid (line 1 pid, 2 data dir, 4 port, 6 listen address, 8 status)."""
    f = Path(data_dir) / "postmaster.pid"
    try:
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    if not lines or not lines[0].strip().isdigit():
        return None

    def line(i: int) -> str:
        return lines[i].strip() if len(lines) > i else ""

    port = int(line(3)) if line(3).isdigit() else None
    host = (line(5).split()[0] if line(5) else "") or "127.0.0.1"
    if host in ("*", "0.0.0.0"):
        host = "127.0.0.1"
    return PostmasterPid(pid=int(line(0)), data_dir=line(1), port=port, host=host, status=line(7))


def pid_alive(pid: int) -> bool:
    try:
        import psutil

        if not psutil.pid_exists(pid):
            return False
        return "postgres" in psutil.Process(pid).name().lower()
    except Exception:  # noqa: BLE001
        return False


def probe_ready(host: str, port: int, timeout: float = 3.0) -> bool:
    """TCP connect + `SELECT 1` as the postgres superuser (trust auth). False while in recovery/startup."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            pass
    except OSError:
        return False

    async def q() -> bool:
        conn = await asyncpg.connect(host=host, port=port, user="postgres", database="postgres", timeout=timeout)
        try:
            return await conn.fetchval("SELECT 1") == 1
        finally:
            await conn.close()

    try:
        return asyncio.run(q())
    except Exception:  # noqa: BLE001  (CannotConnectNow during recovery, refused, timeouts...)
        return False


def wait_until_ready(data_dir: Path, *, timeout: float = 180.0, interval: float = 2.0, log: LogFn = print,
                     probe: Callable[[str, int], bool] = probe_ready,
                     clock: Callable[[], float] = time.monotonic,
                     sleep: Callable[[float], None] = time.sleep) -> PostmasterPid:
    """Poll postmaster.pid + the readiness probe until the server accepts connections."""
    start = clock()
    last_log = -1e9
    while True:
        info = read_postmaster_pid(data_dir)
        elapsed = clock() - start
        if info is not None and info.port and pid_alive_or_unknown(info.pid) and probe(info.host, info.port):
            log(f"[pg] ready on {info.host}:{info.port} after {elapsed:.0f}s")
            return info
        if elapsed >= timeout:
            raise TimeoutError(f"embedded PostgreSQL in {data_dir} not ready after {timeout:.0f}s "
                               f"(postmaster.pid={info}); see {Path(data_dir) / 'log'}")
        if elapsed - last_log >= 10:
            last_log = elapsed
            state = f"pid={info.pid} port={info.port} status={info.status or '?'}" if info else "no postmaster.pid yet"
            log(f"[pg] waiting for PostgreSQL (crash recovery?) {elapsed:.0f}s/{timeout:.0f}s: {state}")
        sleep(interval)


# indirection so tests can stub process liveness
def pid_alive_or_unknown(pid: int) -> bool:
    return pid_alive(pid)


def ensure_embedded_pg(data_dir: Path, *, ready_timeout: float = 180.0, log: LogFn = print,
                       starter: Callable[[Path], Any] | None = None,
                       probe: Callable[[str, int], bool] = probe_ready,
                       sleep: Callable[[float], None] = time.sleep) -> EmbeddedPg:
    data_dir = Path(data_dir)
    info = read_postmaster_pid(data_dir)
    if info is not None and info.port and pid_alive_or_unknown(info.pid):
        if probe(info.host, info.port):
            log(f"[pg] reusing PostgreSQL already running for {data_dir} (pid={info.pid}, port={info.port})")
            return EmbeddedPg(data_dir, info.host, info.port, started_by_us=False)
        log(f"[pg] PostgreSQL pid={info.pid} is running but not accepting connections yet; waiting ...")
        ready = wait_until_ready(data_dir, timeout=ready_timeout, log=log, probe=probe, sleep=sleep)
        return EmbeddedPg(data_dir, ready.host, ready.port or 0, started_by_us=False)
    if info is not None:
        log(f"[pg] stale postmaster.pid (pid={info.pid} not running); starting a new server")
    if starter is None and sys.platform == "win32":
        # Start the postmaster from a helper process in its OWN process group, so a Ctrl+C / CTRL_BREAK sent to
        # the dev console doesn't hit PostgreSQL directly; dev.py then stops the worker first and PostgreSQL last.
        _start_detached(data_dir, log)
        ready = wait_until_ready(data_dir, timeout=ready_timeout, log=log, probe=probe, sleep=sleep)
        return EmbeddedPg(data_dir, ready.host, ready.port or 0, started_by_us=True)
    start = starter or (lambda d: start_pgserver(d, persistent=True))
    try:
        srv = start(data_dir)
        uri = srv.get_uri()
        parts = urlsplit(uri)
        return EmbeddedPg(data_dir, parts.hostname or "127.0.0.1", int(parts.port or 5432), started_by_us=True)
    except subprocess.TimeoutExpired:
        log("[pg] pg_ctl start timed out (pgserver uses a fixed 10 s); the server is probably doing crash "
            "recovery after an unclean stop. Polling for readiness ...")
        ready = wait_until_ready(data_dir, timeout=ready_timeout, log=log, probe=probe, sleep=sleep)
        return EmbeddedPg(data_dir, ready.host, ready.port or 0, started_by_us=True)


def _start_detached(data_dir: Path, log: LogFn) -> None:
    """Run pgserver's start in a child process with CREATE_NEW_PROCESS_GROUP (Windows). A pg_ctl timeout in the
    helper (crash recovery) is fine: the caller polls readiness afterwards."""
    backend_dir = Path(__file__).resolve().parents[2]
    code = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
            "from app.core.pgdev import start_pgserver; start_pgserver(Path(sys.argv[2]), persistent=True)")
    proc = subprocess.run([sys.executable, "-c", code, str(backend_dir), str(data_dir)], capture_output=True,
                          text=True, creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0), timeout=600)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout).strip().splitlines()[-1:] or [""]
        log(f"[pg] start helper exited {proc.returncode} ({tail[0][:200]}); polling for readiness ...")


def pg_ctl_path() -> Path:
    import pgserver

    exe = "pg_ctl.exe" if sys.platform == "win32" else "pg_ctl"
    return Path(pgserver.__file__).parent / "pginstall" / "bin" / exe


def stop_embedded_pg(data_dir: Path, *, timeout: int = 60, log: LogFn = print) -> bool:
    """`pg_ctl stop -m fast -w`. Returns True if a server was stopped (or none was running)."""
    data_dir = Path(data_dir)
    info = read_postmaster_pid(data_dir)
    if info is None or not pid_alive_or_unknown(info.pid):
        log(f"[pg] not running ({data_dir})")
        return True
    log(f"[pg] stopping PostgreSQL pid={info.pid} (fast shutdown) ...")
    res = subprocess.run([str(pg_ctl_path()), "stop", "-D", str(data_dir), "-m", "fast", "-w", "-t", str(timeout)],
                         capture_output=True, text=True)
    out = (res.stdout or res.stderr).strip()
    log(f"[pg] {out or 'pg_ctl exit ' + str(res.returncode)}")
    return res.returncode == 0
