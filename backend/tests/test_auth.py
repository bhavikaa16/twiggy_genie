"""Tests for JWT auth, signup/login, profile endpoints, and health/ready."""

from __future__ import annotations

import uuid

from httpx import AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import create_access_token
from app.db.models import User


async def test_health_and_ready(client: AsyncClient) -> None:
    health = await client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}

    ready = await client.get("/ready")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready"}


async def test_signup_login_and_profile_flow(
    client: AsyncClient,
    cleanup_emails: list[str],
) -> None:
    email = f"phase1-{uuid.uuid4().hex[:10]}@example.com"
    cleanup_emails.append(email)

    signup_resp = await client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "diet": "vegetarian",
            "allergens": ["peanuts", "milk"],
            "city": "Bangalore",
            "address": "12 MG Road",
            "default_budget": 600,
        },
    )
    assert signup_resp.status_code == 201, signup_resp.text
    body = signup_resp.json()
    assert "token" in body
    assert body["user"]["email"] == email
    assert body["user"]["diet"] == "veg"
    assert body["user"]["allergens"] == ["dairy", "peanut"]
    assert body["user"]["city"] == "Bengaluru"
    assert body["user"]["default_budget"] == 600
    assert body["user"]["is_eval"] is False

    # Duplicate email must fail with 409.
    dup_resp = await client.post(
        "/api/auth/signup",
        json={
            "email": email.upper(),
            "password": "StrongPassword123!",
            "diet": "veg",
            "city": "Bengaluru",
        },
    )
    assert dup_resp.status_code == 409
    assert dup_resp.json()["error"]["code"] == "EMAIL_EXISTS"

    # Wrong password returns 401.
    bad_login = await client.post(
        "/api/auth/login",
        json={"email": email, "password": "WrongPassword!"},
    )
    assert bad_login.status_code == 401

    # Valid login works.
    login_resp = await client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPassword123!"},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # GET /api/profile
    me = await client.get("/api/profile", headers=headers)
    assert me.status_code == 200
    assert me.json()["email"] == email
    initial_lat = me.json()["lat"]

    # PUT /api/profile normalizes allergens ("nuts" -> peanut + tree_nut) and updates city coords.
    upd = await client.put(
        "/api/profile",
        headers=headers,
        json={
            "city": "Bombay",
            "allergens": ["nuts", "prawn"],
            "address": "Bandra West",
            "default_budget": 900,
        },
    )
    assert upd.status_code == 200, upd.text
    updated = upd.json()
    assert updated["city"] == "Mumbai"
    assert updated["allergens"] == ["peanut", "shellfish", "tree_nut"]
    assert updated["address"] == "Bandra West"
    assert updated["default_budget"] == 900
    assert updated["lat"] != initial_lat


async def test_profile_requires_valid_token(client: AsyncClient) -> None:
    missing = await client.get("/api/profile")
    assert missing.status_code == 401

    garbage = await client.get(
        "/api/profile", headers={"Authorization": "Bearer not-a-jwt"}
    )
    assert garbage.status_code == 401

    expired = create_access_token(uuid.uuid4(), expires_days=-1)
    exp_resp = await client.get(
        "/api/profile", headers={"Authorization": f"Bearer {expired}"}
    )
    assert exp_resp.status_code == 401
    assert exp_resp.json()["error"]["code"] == "TOKEN_EXPIRED"


async def test_signup_rejects_unknown_allergen(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/auth/signup",
        json={
            "email": f"bad-{uuid.uuid4().hex[:8]}@example.com",
            "password": "StrongPassword123!",
            "diet": "veg",
            "allergens": ["kryptonite"],
            "city": "Bengaluru",
        },
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "UNKNOWN_ALLERGEN"


async def test_signup_unknown_city_rejected(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    email = f"nocity-{uuid.uuid4().hex[:8]}@example.com"
    resp = await client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "diet": "veg",
            "city": "Atlantis",
        },
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "UNKNOWN_CITY"
    await db_session.execute(delete(User).where(User.email == email))
    await db_session.commit()
