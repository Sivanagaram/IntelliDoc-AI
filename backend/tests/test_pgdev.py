"""Unit tests for embedded-Postgres management (reuse a running postmaster, survive pg_ctl start timeouts)."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.core import pgdev


def write_pid(d: Path, pid: int = 4242, port: int = 54906, status: str = "ready") -> None:
    d.mkdir(parents=True, exist_ok=True)
    (d / "postmaster.pid").write_text(f"{pid}\n{d.as_posix()}\n1796725281\n{port}\n\n127.0.0.1\n\n{status}\n")


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def now(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


def test_read_postmaster_pid_parses_real_layout(tmp_path):
    write_pid(tmp_path, pid=30320, port=54906, status="ready")
    info = pgdev.read_postmaster_pid(tmp_path)
    assert info == pgdev.PostmasterPid(pid=30320, data_dir=tmp_path.as_posix(), port=54906, host="127.0.0.1",
                                       status="ready")
    (tmp_path / "postmaster.pid").write_text("garbage\n")
    assert pgdev.read_postmaster_pid(tmp_path) is None
    assert pgdev.read_postmaster_pid(tmp_path / "missing") is None


def test_reuses_running_ready_postmaster_without_starting(tmp_path, monkeypatch):
    write_pid(tmp_path)
    monkeypatch.setattr(pgdev, "pid_alive_or_unknown", lambda pid: True)

    def starter(_d: Path) -> None:
        raise AssertionError("must not start a second server")

    pg = pgdev.ensure_embedded_pg(tmp_path, starter=starter, probe=lambda h, p: True, log=lambda m: None)
    assert (pg.port, pg.host, pg.started_by_us) == (54906, "127.0.0.1", False)
    assert pg.uri == "postgresql://postgres:@127.0.0.1:54906/postgres"


def test_running_but_recovering_postmaster_is_waited_for(tmp_path, monkeypatch):
    write_pid(tmp_path, status="starting")
    monkeypatch.setattr(pgdev, "pid_alive_or_unknown", lambda pid: True)
    calls = {"n": 0}

    def probe(h: str, p: int) -> bool:
        calls["n"] += 1
        return calls["n"] >= 4          # ready on the 4th probe

    logs: list[str] = []
    pg = pgdev.ensure_embedded_pg(tmp_path, starter=lambda d: (_ for _ in ()).throw(AssertionError()),
                                  probe=probe, log=logs.append, sleep=lambda s: None)
    assert pg.started_by_us is False and pg.port == 54906
    assert any("not accepting connections yet" in m for m in logs) and any("ready on" in m for m in logs)


def test_start_timeout_is_survived_by_polling_readiness(tmp_path, monkeypatch):
    """pgserver's pg_ctl -w start (10 s) times out during crash recovery: poll postmaster.pid + probe instead."""
    monkeypatch.setattr(pgdev, "pid_alive_or_unknown", lambda pid: True)
    probes = {"n": 0}

    def starter(d: Path) -> None:
        write_pid(d, port=55555, status="starting")      # postmaster launched but still recovering
        raise subprocess.TimeoutExpired(cmd="pg_ctl -w start", timeout=10)

    def probe(h: str, p: int) -> bool:
        probes["n"] += 1
        return probes["n"] > 20                          # ~40 s of "recovery" at 2 s intervals

    logs: list[str] = []
    pg = pgdev.ensure_embedded_pg(tmp_path, starter=starter, probe=probe, log=logs.append, sleep=lambda s: None)
    assert (pg.port, pg.started_by_us) == (55555, True)
    assert any("timed out" in m for m in logs)


def test_wait_until_ready_gives_up_after_timeout(tmp_path, monkeypatch):
    write_pid(tmp_path, status="starting")
    monkeypatch.setattr(pgdev, "pid_alive_or_unknown", lambda pid: True)
    clock = FakeClock()
    logs: list[str] = []
    with pytest.raises(TimeoutError, match="not ready after 180s"):
        pgdev.wait_until_ready(tmp_path, timeout=180, interval=2, probe=lambda h, p: False, log=logs.append,
                               clock=clock.now, sleep=clock.sleep)
    assert clock.t >= 180
    assert 10 <= len([m for m in logs if "waiting for PostgreSQL" in m]) <= 20   # progress roughly every 10 s


def test_stale_pid_file_starts_new_server(tmp_path, monkeypatch):
    write_pid(tmp_path, pid=999999)
    monkeypatch.setattr(pgdev, "pid_alive_or_unknown", lambda pid: False)

    class Srv:
        def get_uri(self) -> str:
            return "postgresql://postgres:@127.0.0.1:60001/postgres"

    pg = pgdev.ensure_embedded_pg(tmp_path, starter=lambda d: Srv(), probe=lambda h, p: False, log=lambda m: None)
    assert (pg.port, pg.started_by_us) == (60001, True)


def test_real_probe_against_test_postgres():
    """The readiness probe works against the live test server (started by conftest)."""
    import os
    from urllib.parse import urlsplit

    parts = urlsplit(os.environ["DATABASE_URL"].replace("+asyncpg", ""))
    assert pgdev.probe_ready(parts.hostname or "127.0.0.1", int(parts.port or 5432)) is True
    assert pgdev.probe_ready("127.0.0.1", 1) is False
