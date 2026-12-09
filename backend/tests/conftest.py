"""Test harness: a real PostgreSQL (pgserver, temp dir), migrated with Alembic, plus FakeMLService."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(Path(__file__).resolve().parent))

_TMP = Path(tempfile.mkdtemp(prefix="intellidoc-test-"))
os.environ.setdefault("STORAGE_DIR", str(_TMP / "storage"))
os.environ.setdefault("FAISS_DIR", str(_TMP / "faiss"))
for _k in ("RATE_LIMIT_LOGIN_PER_MINUTE", "RATE_LIMIT_LOGIN_EMAIL_PER_MINUTE", "RATE_LIMIT_REGISTER_PER_MINUTE",
           "RATE_LIMIT_REFRESH_PER_MINUTE", "RATE_LIMIT_UPLOAD_PER_MINUTE"):
    os.environ[_k] = "100000"   # tests that exercise the limits lower them explicitly
os.environ["LOG_LEVEL"] = "WARNING"
os.environ["WORKER_BACKOFF_BASE_SECONDS"] = "0"
os.environ["ML_BACKEND"] = "fake"

_PG = None
if not os.environ.get("TEST_DATABASE_URL"):
    from app.core.pgdev import ensure_database_sync, start_pgserver, with_database

    _PG = start_pgserver(_TMP / "pg", persistent=False)
    _uri = _PG.get_uri()
    ensure_database_sync(_uri, "intellidoc_test")
    os.environ["DATABASE_URL"] = with_database(_uri, "intellidoc_test")
else:
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]

from app.core.pgdev import run_migrations  # noqa: E402

run_migrations(os.environ["DATABASE_URL"])

import httpx  # noqa: E402
from fake_ml import FakeMLService  # noqa: E402

from app.core import ml as ml_mod  # noqa: E402

FAKE = FakeMLService()
ml_mod.set_ml(FAKE)


def pytest_sessionfinish(session: Any, exitstatus: int) -> None:
    if _PG is not None:
        try:
            _PG.cleanup()
        except Exception:  # noqa: BLE001
            pass
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    from app.core.security import rate_limiter

    rate_limiter.reset()
    yield
    rate_limiter.reset()


@pytest.fixture(scope="session")
def fake_ml() -> FakeMLService:
    return FAKE


@pytest.fixture(scope="session")
async def app() -> AsyncIterator[Any]:
    from app.core.startup import bootstrap_ml_data
    from app.main import create_app
    from app.modules.audit.service import register_subscribers

    application = create_app(run_startup=False)
    register_subscribers()
    await bootstrap_ml_data()
    yield application
    from app.core.db import dispose_engine

    await dispose_engine()


@pytest.fixture
async def client(app: Any) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test/api/v1", timeout=60) as c:
        yield c


class Org:
    def __init__(self, client: httpx.AsyncClient, tokens: dict[str, Any], email: str, password: str) -> None:
        self.client = client
        self.tokens = tokens
        self.email = email
        self.password = password

    @property
    def h(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.tokens['access_token']}"}

    async def me(self) -> dict[str, Any]:
        r = await self.client.get("/auth/me", headers=self.h)
        assert r.status_code == 200, r.text
        return r.json()

    async def add_user(self, role: str) -> dict[str, str]:
        email = f"{role}-{uuid.uuid4().hex[:8]}@example.com"
        r = await self.client.post("/users/invitations", json={"email": email, "role": role}, headers=self.h)
        assert r.status_code == 201, r.text
        r2 = await self.client.post("/auth/invitations/accept",
                                    json={"token": r.json()["token"], "full_name": role.title(),
                                          "password": "s3cret-pass!"})
        assert r2.status_code == 200, r2.text
        return {"Authorization": f"Bearer {r2.json()['access_token']}"}


async def register(client: httpx.AsyncClient, org_name: str | None = None) -> Org:
    email = f"admin-{uuid.uuid4().hex[:10]}@example.com"
    pw = "correct-horse-battery"
    r = await client.post("/auth/register", json={"org_name": org_name or f"Org {uuid.uuid4().hex[:6]}",
                                                  "full_name": "Ada Admin", "email": email, "password": pw})
    assert r.status_code == 201, r.text
    return Org(client, r.json(), email, pw)


def pdf(text: str) -> bytes:
    """Minimal '%PDF-' payload; FakeMLService treats the remainder as native text (pages split on \\f)."""
    return b"%PDF-1.4\n" + text.encode()


def invoice_text(number: str = "INV-1001", vendor: str = "Acme Supplies Ltd", total: str = "1500.00",
                 iban: str = "DE89370400440532013000", extra: str = "") -> str:
    return (f"INVOICE\nVendor: {vendor}\nInvoice Number: {number}\nInvoice Date: 2026-11-01\n"
            f"Total: {total}\nIBAN: {iban}\nContact: billing@acme.example\n{extra}")


async def upload(org: Org, files: list[tuple[str, bytes]], tags: str | None = None) -> dict[str, Any]:
    data = {"tags": tags} if tags else {}
    r = await org.client.post("/documents", headers=org.h, data=data,
                              files=[("files[]", (name, content, "application/octet-stream"))
                                     for name, content in files])
    assert r.status_code == 202, r.text
    return r.json()


async def drain_jobs(max_jobs: int = 100) -> int:
    from app.pipeline.orchestrator import run_once

    n = 0
    while n < max_jobs and await run_once("test-worker"):
        n += 1
    return n
