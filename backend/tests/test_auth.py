from __future__ import annotations

import uuid

from conftest import register


async def test_register_login_me(client):
    org = await register(client, "Acme Corp")
    assert org.tokens["token_type"] == "bearer"
    assert org.tokens["expires_in"] == 900
    me = await org.me()
    assert me["role"] == "admin"
    assert me["org"]["name"] == "Acme Corp"
    assert me["org"]["slug"].startswith("acme-corp")
    r = await client.post("/auth/login", json={"email": org.email.upper(), "password": org.password})
    assert r.status_code == 200
    assert set(r.json()) == {"access_token", "refresh_token", "token_type", "expires_in"}


async def test_register_duplicate_email_conflict(client):
    org = await register(client)
    r = await client.post("/auth/register", json={"org_name": "X", "full_name": "Y", "email": org.email,
                                                  "password": "another-password"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "AUTH_EMAIL_TAKEN"


async def test_login_bad_password_envelope(client):
    org = await register(client)
    r = await client.post("/auth/login", json={"email": org.email, "password": "wrong-password"})
    assert r.status_code == 401
    err = r.json()["error"]
    assert err["code"] == "AUTH_INVALID_CREDENTIALS"
    assert err["request_id"] and "message" in err and "details" in err


async def test_error_envelopes_401_422_404(client):
    r = await client.get("/auth/me")
    assert r.status_code == 401 and r.json()["error"]["code"] == "UNAUTHENTICATED"
    r = await client.post("/auth/register", json={"org_name": "", "email": "nope"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"
    assert r.json()["error"]["details"]["errors"]
    org = await register(client)
    r = await client.get(f"/documents/{uuid.uuid4()}", headers=org.h)
    assert r.status_code == 404 and r.json()["error"]["code"] == "DOCUMENT_NOT_FOUND"
    r = await client.get("/no/such/route", headers=org.h)
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"
    r = await client.get("/auth/me", headers={"Authorization": "Bearer garbage"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "AUTH_TOKEN_INVALID"


async def test_refresh_rotation_and_reuse_detection(client):
    org = await register(client)
    rt1 = org.tokens["refresh_token"]
    r = await client.post("/auth/refresh", json={"refresh_token": rt1})
    assert r.status_code == 200
    rt2 = r.json()["refresh_token"]
    assert rt2 != rt1
    # rotated token still works once
    r = await client.post("/auth/refresh", json={"refresh_token": rt2})
    assert r.status_code == 200
    rt3 = r.json()["refresh_token"]
    # replaying the first token = reuse -> 401 and the whole family (rt3) is revoked
    r = await client.post("/auth/refresh", json={"refresh_token": rt1})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "AUTH_REFRESH_REUSED"
    r = await client.post("/auth/refresh", json={"refresh_token": rt3})
    assert r.status_code == 401
    # audit trail captured the reuse (rt1 replay + revoked rt3 presented)
    r = await client.get("/audit-logs", params={"action": "auth.refresh_reuse_detected"}, headers=org.h)
    assert r.status_code == 200 and r.json()["total"] == 2


async def test_logout_revokes_refresh(client):
    org = await register(client)
    r = await client.post("/auth/logout", json={"refresh_token": org.tokens["refresh_token"]}, headers=org.h)
    assert r.status_code == 204
    r = await client.post("/auth/refresh", json={"refresh_token": org.tokens["refresh_token"]})
    assert r.status_code == 401


async def test_invitation_flow_and_users_admin(client):
    org = await register(client)
    r = await client.post("/users/invitations", json={"email": "Rev@Example.com", "role": "reviewer"}, headers=org.h)
    assert r.status_code == 201
    inv = r.json()
    assert inv["email"] == "rev@example.com" and inv["role"] == "reviewer" and inv["token"]
    r = await client.post("/auth/invitations/accept", json={"token": inv["token"], "full_name": "Rita Reviewer",
                                                            "password": "reviewer-pass"})
    assert r.status_code == 200
    rh = {"Authorization": f"Bearer {r.json()['access_token']}"}
    me = (await client.get("/auth/me", headers=rh)).json()
    assert me["role"] == "reviewer" and me["org"]["id"] == (await org.me())["org"]["id"]
    # token is single-use
    r = await client.post("/auth/invitations/accept", json={"token": inv["token"], "full_name": "X",
                                                            "password": "reviewer-pass"})
    assert r.status_code == 404
    users = (await client.get("/users", headers=org.h)).json()
    assert users["total"] == 2 and users["next_cursor"] is None
    page = (await client.get("/users", params={"limit": 1}, headers=org.h)).json()
    assert len(page["items"]) == 1 and page["next_cursor"]
    page2 = (await client.get("/users", params={"limit": 1, "cursor": page["next_cursor"]}, headers=org.h)).json()
    assert page2["items"][0]["id"] != page["items"][0]["id"]
    rev_id = me["id"]
    r = await client.patch(f"/users/{rev_id}", json={"role": "analyst", "full_name": "Rita A."}, headers=org.h)
    assert r.status_code == 200 and r.json()["role"] == "analyst"
    r = await client.patch(f"/users/{rev_id}", json={"is_active": False}, headers=org.h)
    assert r.status_code == 200
    r = await client.get("/auth/me", headers=rh)
    assert r.status_code == 401
    # can't demote yourself
    admin_id = (await org.me())["id"]
    r = await client.patch(f"/users/{admin_id}", json={"role": "viewer"}, headers=org.h)
    assert r.status_code == 409
    r = await client.get("/users", params={"role": "analyst"}, headers=org.h)
    assert r.json()["total"] == 1


async def test_organization_get_patch(client):
    org = await register(client)
    r = await client.get("/organization", headers=org.h)
    assert r.status_code == 200
    body = r.json()
    assert body["settings"] == {"llm_provider": "gemini", "redact_pii": True, "review_threshold": 0.7,
                                "retention_days": 30}
    r = await client.patch("/organization", json={"name": "Renamed", "settings": {"review_threshold": 0.5}},
                           headers=org.h)
    assert r.status_code == 200
    assert r.json()["name"] == "Renamed" and r.json()["settings"]["review_threshold"] == 0.5
    assert r.json()["settings"]["llm_provider"] == "gemini"
    r = await client.patch("/organization", json={"settings": {"review_threshold": 7}}, headers=org.h)
    assert r.status_code == 422


async def test_audit_logs_filters(client):
    org = await register(client)
    await client.patch("/organization", json={"name": "N2"}, headers=org.h)
    r = await client.get("/audit-logs", headers=org.h)
    actions = [a["action"] for a in r.json()["items"]]
    assert "auth.register" in actions and "organization.update" in actions
    me = await org.me()
    r = await client.get("/audit-logs", params={"action": "organization.*", "actor_id": me["id"]}, headers=org.h)
    items = r.json()["items"]
    assert items and all(a["action"].startswith("organization.") for a in items)
    assert items[0]["actor"] == {"id": me["id"], "full_name": "Ada Admin"}
    r = await client.get("/audit-logs", params={"from": "2999-01-01T00:00:00Z"}, headers=org.h)
    assert r.json()["total"] == 0


async def test_audit_logs_append_only_in_db(app):
    from sqlalchemy import text

    from app.core.db import get_sessionmaker

    async with get_sessionmaker()() as s:
        try:
            await s.execute(text("UPDATE audit_logs SET action = 'tampered'"))
            await s.commit()
            raise AssertionError("audit_logs update should be rejected")
        except Exception as exc:  # noqa: BLE001
            assert "append-only" in str(exc)
            await s.rollback()
