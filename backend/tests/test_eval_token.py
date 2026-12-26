"""Tests for POST /api/eval/token and normalization guardrails."""

from __future__ import annotations

import uuid

from httpx import AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import decode_access_token
from app.db.models import User
from app.domain.eta import calculate_eta_minutes, get_city_centre, haversine_km


async def test_eval_token_creates_fresh_user_with_normalized_profile(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    created_ids: list[uuid.UUID] = []
    try:
        r1 = await client.post(
            "/api/eval/token",
            json={
                "diet": "veg",
                "allergens": ["peanuts", "wheat"],
                "city": "Bangalore",
                "budget": 500,
            },
        )
        assert r1.status_code == 200, r1.text
        t1 = r1.json()["token"]
        uid1 = uuid.UUID(decode_access_token(t1)["sub"])
        created_ids.append(uid1)

        r2 = await client.post(
            "/api/eval/token",
            json={
                "diet": "veg",
                "allergens": ["nuts"],
                "city": "Bengaluru",
                "budget": 500,
            },
        )
        assert r2.status_code == 200, r2.text
        t2 = r2.json()["token"]
        uid2 = uuid.UUID(decode_access_token(t2)["sub"])
        created_ids.append(uid2)

        assert uid1 != uid2

        p1 = await client.get(
            "/api/profile", headers={"Authorization": f"Bearer {t1}"}
        )
        assert p1.status_code == 200
        d1 = p1.json()
        assert d1["is_eval"] is True
        assert d1["diet"] == "veg"
        assert d1["allergens"] == ["gluten", "peanut"]
        assert d1["city"] == "Bengaluru"
        assert d1["default_budget"] == 500
        mean_lat, mean_lng = get_city_centre("Bengaluru")
        assert abs(d1["lat"] - mean_lat) < 1e-6
        assert abs(d1["lng"] - mean_lng) < 1e-6

        p2 = await client.get(
            "/api/profile", headers={"Authorization": f"Bearer {t2}"}
        )
        assert p2.status_code == 200
        assert p2.json()["allergens"] == ["peanut", "tree_nut"]
    finally:
        if created_ids:
            await db_session.execute(delete(User).where(User.id.in_(created_ids)))
            await db_session.commit()


async def test_eval_token_rejects_unknown_allergen(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/eval/token",
        json={
            "diet": "veg",
            "allergens": ["mystery_spice"],
            "city": "Bengaluru",
            "budget": 500,
        },
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "UNKNOWN_ALLERGEN"


def test_haversine_eta_formula() -> None:
    lat, lng = get_city_centre("Bengaluru")
    assert haversine_km(lat, lng, lat, lng) == 0.0
    assert calculate_eta_minutes(15, lat, lng, lat, lng) == 15
    # ~1 km north should add ceil(1 / 25 * 60) = 3 minutes.
    eta = calculate_eta_minutes(10, lat, lng, lat + 0.009, lng)
    assert eta == 13
