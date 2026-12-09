"""Login brute-force protection (06-agent-tasks A1): 5/min/IP login limit, lockout after 10 failures."""
from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from conftest import register


@pytest.fixture
def spec_limits(monkeypatch):
    """Restore the production defaults for the auth buckets (conftest disables them for the rest of the suite)."""
    from app.core.config import Settings, get_settings

    defaults = Settings.model_fields
    s = get_settings()
    for k in ("rate_limit_login_per_minute", "rate_limit_login_email_per_minute", "rate_limit_register_per_minute",
              "rate_limit_refresh_per_minute", "login_lockout_threshold", "login_lockout_minutes"):
        monkeypatch.setattr(s, k, defaults[k].default)
    return s


def test_spec_defaults():
    from app.core.config import Settings

    d = {k: f.default for k, f in Settings.model_fields.items()}
    assert d["rate_limit_login_per_minute"] == 5 and d["rate_limit_login_email_per_minute"] == 5
    assert d["rate_limit_register_per_minute"] == 10 and d["rate_limit_refresh_per_minute"] == 30
    assert d["login_lockout_threshold"] == 10 and d["login_lockout_minutes"] == 15


async def test_sixth_login_in_a_minute_from_one_ip_is_429(client, spec_limits):
    org = await register(client)
    codes = []
    for i in range(6):
        email = org.email if i % 2 == 0 else f"nobody-{uuid.uuid4().hex[:6]}@example.com"
        r = await client.post("/auth/login", json={"email": email, "password": "wrong-password"})
        codes.append(r.status_code)
    assert codes == [401, 401, 401, 401, 401, 429]
    body = r.json()["error"]
    assert body["code"] == "RATE_LIMITED" and body["details"]["retry_after_seconds"] >= 1
    # even a correct password is rate-limited from that IP for the rest of the window
    r = await client.post("/auth/login", json={"email": org.email, "password": org.password})
    assert r.status_code == 429


async def test_per_ip_email_bucket(client, spec_limits, monkeypatch):
    org = await register(client)
    monkeypatch.setattr(spec_limits, "rate_limit_login_per_minute", 100)   # isolate the IP+email bucket
    codes = [(await client.post("/auth/login", json={"email": org.email, "password": "nope-nope"})).status_code
             for _ in range(6)]
    assert codes == [401] * 5 + [429]
    other = await register(client)   # a different email from the same IP is still allowed
    r = await client.post("/auth/login", json={"email": other.email, "password": other.password})
    assert r.status_code == 200


async def test_register_and_refresh_buckets_are_separate(client, spec_limits):
    codes = []
    for _ in range(11):
        r = await client.post("/auth/register", json={"org_name": "R", "full_name": "R R", "password": "pass-word-1",
                                                      "email": f"r-{uuid.uuid4().hex[:8]}@example.com"})
        codes.append(r.status_code)
    assert codes == [201] * 10 + [429]
    # login and refresh have their own buckets: unaffected by the exhausted register bucket
    from app.core.security import rate_limiter

    rate_limiter._hits.pop(("register", "127.0.0.1"), None)
    org = await register(client)
    r_ok = await client.post("/auth/login", json={"email": org.email, "password": org.password})
    assert r_ok.status_code == 200
    tokens = r_ok.json()
    for _ in range(3):
        r = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        assert r.status_code == 200
        tokens = r.json()


async def test_lockout_after_10_failures_refuses_correct_password_until_expiry(client, monkeypatch):
    from app.core.config import get_settings
    from app.modules.auth import service as auth_service

    s = get_settings()
    monkeypatch.setattr(s, "login_lockout_threshold", 10)
    monkeypatch.setattr(s, "login_lockout_minutes", 15)
    org = await register(client)
    codes = [(await client.post("/auth/login", json={"email": org.email, "password": "bad-password"})).status_code
             for _ in range(10)]
    assert codes == [401] * 9 + [423]
    r = await client.post("/auth/login", json={"email": org.email, "password": org.password})
    assert r.status_code == 423
    err = r.json()["error"]
    assert err["code"] == "AUTH_ACCOUNT_LOCKED" and 0 < err["details"]["retry_after"] <= 15 * 60 + 1

    # still locked after 14 minutes, unlocked after 15
    real_now = auth_service.utcnow
    monkeypatch.setattr(auth_service, "utcnow", lambda: real_now() + timedelta(minutes=14))
    assert (await client.post("/auth/login", json={"email": org.email, "password": org.password})).status_code == 423
    monkeypatch.setattr(auth_service, "utcnow", lambda: real_now() + timedelta(minutes=15, seconds=5))
    r = await client.post("/auth/login", json={"email": org.email, "password": org.password})
    assert r.status_code == 200

    # persisted in the DB + audited (no password in metadata)
    from sqlalchemy import text

    from app.core.db import get_sessionmaker

    async with get_sessionmaker()() as sess:
        row = (await sess.execute(text("SELECT failed_login_count, locked_until FROM users WHERE email=:e"),
                                  {"e": org.email})).one()
    assert row == (0, None)
    logs = (await client.get("/audit-logs", params={"action": "auth.*", "limit": 100},
                             headers={"Authorization": f"Bearer {r.json()['access_token']}"})).json()["items"]
    actions = [a["action"] for a in logs]
    assert actions.count("auth.login_failed") == 10 and actions.count("auth.account_locked") == 1
    assert all("password" not in str(a["metadata"]).lower() for a in logs)


async def test_success_resets_failure_counter(client, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "login_lockout_threshold", 10)
    org = await register(client)
    for _ in range(9):
        assert (await client.post("/auth/login", json={"email": org.email, "password": "x-wrong-x"})).status_code == 401
    assert (await client.post("/auth/login", json={"email": org.email, "password": org.password})).status_code == 200
    # counter was reset: 9 more failures still don't lock
    for _ in range(9):
        assert (await client.post("/auth/login", json={"email": org.email, "password": "x-wrong-x"})).status_code == 401
    assert (await client.post("/auth/login", json={"email": org.email, "password": org.password})).status_code == 200


async def test_unknown_email_does_not_reveal_existence(client):
    org = await register(client)
    unknown = f"ghost-{uuid.uuid4().hex[:8]}@example.com"
    r_known = await client.post("/auth/login", json={"email": org.email, "password": "wrong-password"})
    r_unknown = await client.post("/auth/login", json={"email": unknown, "password": "wrong-password"})
    assert r_known.status_code == r_unknown.status_code == 401
    ek, eu = r_known.json()["error"], r_unknown.json()["error"]
    assert (ek["code"], ek["message"], ek["details"]) == (eu["code"], eu["message"], eu["details"])
    # unknown emails never lock (there is no account), they just keep getting 401
    for _ in range(12):
        assert (await client.post("/auth/login", json={"email": unknown, "password": "x"})).status_code == 401
