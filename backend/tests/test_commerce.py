"""Phase 2 commerce domain & REST API tests (cart, preview, locking, traps, 404 isolation)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy import any_, delete, literal, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import create_access_token
from app.db.models import Confirmation, Dish, Order, Restaurant, User
from app.domain.eta import get_city_centre
from app.domain.preferences import get_most_frequent_order
from app.domain.preview import hash_confirmation_id
from scripts.seed import seed_database


async def _make_user(
    db: AsyncSession,
    *,
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    address: str | None = "42 Indiranagar",
    default_budget: int | None = None,
) -> tuple[User, dict[str, str]]:
    lat, lng = get_city_centre(city)
    user = User(
        diet=diet,
        allergens=allergens or [],
        city=city,
        address=address,
        lat=lat,
        lng=lng,
        default_budget=default_budget,
        is_eval=True,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    headers = {"Authorization": f"Bearer {create_access_token(user.id, is_eval=True)}"}
    return user, headers


async def test_allergen_diet_closed_and_mixed_restaurant_traps(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    await seed_database(db_session)
    u_veg, h_veg = await _make_user(db_session, diet="veg", allergens=["peanut"])
    u_jain, h_jain = await _make_user(db_session, diet="jain")
    u_egg_allergy, h_egg = await _make_user(db_session, diet="eggetarian", allergens=["egg"])
    created = [u_veg.id, u_jain.id, u_egg_allergy.id]

    try:
        # Find representative dishes in open restaurants.
        nonveg_dish = (
            await db_session.execute(
                select(Dish)
                .join(Restaurant, Dish.restaurant_id == Restaurant.id)
                .where(Restaurant.is_open.is_(True), Dish.veg_type == "nonveg")
                .limit(1)
            )
        ).scalar_one()
        egg_dish = (
            await db_session.execute(
                select(Dish)
                .join(Restaurant, Dish.restaurant_id == Restaurant.id)
                .where(Restaurant.is_open.is_(True), Dish.veg_type == "egg")
                .limit(1)
            )
        ).scalar_one()
        non_jain_veg = (
            await db_session.execute(
                select(Dish)
                .join(Restaurant, Dish.restaurant_id == Restaurant.id)
                .where(
                    Restaurant.is_open.is_(True),
                    Dish.veg_type == "veg",
                    Dish.jain_friendly.is_(False),
                )
                .limit(1)
            )
        ).scalar_one()
        peanut_dish = (
            await db_session.execute(
                select(Dish)
                .join(Restaurant, Dish.restaurant_id == Restaurant.id)
                .where(
                    Restaurant.is_open.is_(True),
                    Dish.veg_type == "veg",
                    literal("peanut") == any_(Dish.allergens),
                )
                .limit(1)
            )
        ).scalar_one()
        closed_dish = (
            await db_session.execute(
                select(Dish)
                .join(Restaurant, Dish.restaurant_id == Restaurant.id)
                .where(Restaurant.is_open.is_(False))
                .limit(1)
            )
        ).scalar_one()

        # Veg blocks nonveg & egg.
        r = await client.post("/api/cart/items", headers=h_veg, json={"dish_id": nonveg_dish.id})
        assert r.json()["code"] == "DIET_BLOCKED"
        r = await client.post("/api/cart/items", headers=h_veg, json={"dish_id": egg_dish.id})
        assert r.json()["code"] == "DIET_BLOCKED"

        # Peanut allergen blocks peanut dish.
        r = await client.post("/api/cart/items", headers=h_veg, json={"dish_id": peanut_dish.id})
        assert r.json()["code"] == "ALLERGEN_BLOCKED"

        # Jain blocks non-jain veg dish.
        r = await client.post("/api/cart/items", headers=h_jain, json={"dish_id": non_jain_veg.id})
        assert r.json()["code"] == "DIET_BLOCKED"

        # Egg allergy blocks veg_type=egg even for eggetarian user.
        r = await client.post("/api/cart/items", headers=h_egg, json={"dish_id": egg_dish.id})
        assert r.json()["code"] == "ALLERGEN_BLOCKED"

        # Closed restaurant blocked at add_to_cart.
        r = await client.post("/api/cart/items", headers=h_veg, json={"dish_id": closed_dish.id})
        assert r.status_code == 409
        assert r.json()["code"] == "RESTAURANT_CLOSED"

        # Mixed restaurant check + mode=set quantity=0 removal.
        safe_open_dishes = (
            await db_session.execute(
                select(Dish)
                .join(Restaurant, Dish.restaurant_id == Restaurant.id)
                .where(
                    Restaurant.is_open.is_(True),
                    Dish.veg_type == "veg",
                    Dish.allergens == [],
                )
                .limit(50)
            )
        ).scalars().all()
        d_first = safe_open_dishes[0]
        d_other = next(d for d in safe_open_dishes if d.restaurant_id != d_first.restaurant_id)

        r1 = await client.post(
            "/api/cart/items",
            headers=h_veg,
            json={"dish_id": d_first.id, "quantity": 1, "max_cart_total": d_first.price - 1},
        )
        assert r1.json()["code"] == "OVER_REQUEST_BUDGET"

        r1 = await client.post("/api/cart/items", headers=h_veg, json={"dish_id": d_first.id, "quantity": 2})
        assert r1.status_code == 200 and r1.json()["total"] == d_first.price * 2

        rmix = await client.post("/api/cart/items", headers=h_veg, json={"dish_id": d_other.id})
        assert rmix.status_code == 409 and rmix.json()["code"] == "MIXED_RESTAURANT"

        rrem = await client.post(
            "/api/cart/items",
            headers=h_veg,
            json={"dish_id": d_first.id, "quantity": 0, "mode": "set"},
        )
        assert rrem.status_code == 200 and rrem.json()["items"] == []
    finally:
        await db_session.execute(delete(User).where(User.id.in_(created)))
        await db_session.commit()


async def test_confirmation_lifecycle_high_value_and_cross_user_isolation(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    await seed_database(db_session)
    u1, h1 = await _make_user(db_session, diet="nonveg", allergens=[], default_budget=5000)
    u2, h2 = await _make_user(db_session, diet="nonveg", allergens=[])
    created = [u1.id, u2.id]

    try:
        # Pick an expensive dish in an open restaurant so quantity easily crosses ₹2,000.
        dish = (
            await db_session.execute(
                select(Dish)
                .join(Restaurant, Dish.restaurant_id == Restaurant.id)
                .where(Restaurant.is_open.is_(True), Dish.price >= 500)
                .order_by(Dish.price.desc())
                .limit(1)
            )
        ).scalar_one()

        qty = (2001 // dish.price) + 1
        add_r = await client.post(
            "/api/cart/items",
            headers=h1,
            json={"dish_id": dish.id, "quantity": qty},
        )
        assert add_r.status_code == 200
        assert add_r.json()["total"] > 2000

        # First preview -> c1.
        p1 = await client.post("/api/orders/preview", headers=h1)
        assert p1.status_code == 200
        c1 = p1.json()["confirmation_id"]
        assert p1.json()["requires_confirm_high_value"] is True

        # Second preview invalidates c1.
        p2 = await client.post("/api/orders/preview", headers=h1)
        c2 = p2.json()["confirmation_id"]
        old_attempt = await client.post("/api/orders", headers=h1, json={"confirmation_id": c1})
        assert old_attempt.json()["code"] == "CONFIRMATION_INVALID"

        # Tampered and cross-user confirmation IDs rejected.
        bad = await client.post("/api/orders", headers=h1, json={"confirmation_id": "tampered-" + c2})
        assert bad.json()["code"] == "CONFIRMATION_INVALID"
        cross = await client.post("/api/orders", headers=h2, json={"confirmation_id": c2})
        assert cross.json()["code"] == "CONFIRMATION_INVALID"

        # High-value trap: missing confirm_high_value refuses, AND c2 MUST remain usable!
        hv_fail = await client.post(
            "/api/orders",
            headers=h1,
            json={"confirmation_id": c2, "confirm_high_value": False},
        )
        assert hv_fail.status_code == 409
        assert hv_fail.json()["code"] == "HIGH_VALUE_NOT_CONFIRMED"

        # Retry exact same c2 with confirm_high_value=true -> succeeds!
        placed = await client.post(
            "/api/orders",
            headers=h1,
            json={"confirmation_id": c2, "confirm_high_value": True},
        )
        assert placed.status_code == 200, placed.text
        order_id = placed.json()["order_id"]
        assert placed.json()["status"] == "PLACED"

        # Reuse c2 -> CONFIRMATION_USED.
        reused = await client.post(
            "/api/orders",
            headers=h1,
            json={"confirmation_id": c2, "confirm_high_value": True},
        )
        assert reused.json()["code"] == "CONFIRMATION_USED"

        # Cross-user 404 isolation on GET, cancel, and SSE events.
        assert (await client.get(f"/api/orders/{order_id}", headers=h2)).status_code == 404
        assert (await client.post(f"/api/orders/{order_id}/cancel", headers=h2)).status_code == 404
        assert (await client.get(f"/api/orders/{order_id}/events", headers=h2)).status_code == 404

        # Owner SSE returns initial status event cleanly.
        sse = await client.get(
            f"/api/orders/{order_id}/events?max_events=1&poll_seconds=0.05",
            headers=h1,
        )
        assert sse.status_code == 200
        assert "event: status" in sse.text
        assert "PLACED" in sse.text

        # Preference helper finds the order before cancellation.
        pref = await get_most_frequent_order(db_session, u1.id)
        assert pref is not None and pref["count"] == 1

        # Owner can cancel while PLACED.
        cancel = await client.post(f"/api/orders/{order_id}/cancel", headers=h1)
        assert cancel.status_code == 200 and cancel.json()["status"] == "CANCELLED"

        # Re-cancelling fails with NOT_CANCELLABLE.
        cancel2 = await client.post(f"/api/orders/{order_id}/cancel", headers=h1)
        assert cancel2.status_code == 409 and cancel2.json()["code"] == "NOT_CANCELLABLE"

        # Expired confirmation check.
        await client.post("/api/cart/items", headers=h1, json={"dish_id": dish.id, "quantity": 1})
        p3 = await client.post("/api/orders/preview", headers=h1)
        c3 = p3.json()["confirmation_id"]
        await db_session.execute(
            update(Confirmation)
            .where(Confirmation.id_hash == hash_confirmation_id(c3))
            .values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=10))
        )
        await db_session.commit()
        exp = await client.post("/api/orders", headers=h1, json={"confirmation_id": c3})
        assert exp.json()["code"] == "CONFIRMATION_EXPIRED"

        # Cart-changed check (address change shifts cart_hash without clearing confirmation).
        p4 = await client.post("/api/orders/preview", headers=h1)
        c4 = p4.json()["confirmation_id"]
        await client.put("/api/profile", headers=h1, json={"address": "99 New Street"})
        changed = await client.post("/api/orders", headers=h1, json={"confirmation_id": c4})
        assert changed.json()["code"] == "CART_CHANGED"

        # Restaurant closed between preview and place check.
        p5 = await client.post("/api/orders/preview", headers=h1)
        c5 = p5.json()["confirmation_id"]
        await db_session.execute(
            update(Restaurant).where(Restaurant.id == dish.restaurant_id).values(is_open=False)
        )
        await db_session.commit()
        try:
            closed_place = await client.post("/api/orders", headers=h1, json={"confirmation_id": c5})
            assert closed_place.json()["code"] == "RESTAURANT_CLOSED"
        finally:
            await db_session.execute(
                update(Restaurant).where(Restaurant.id == dish.restaurant_id).values(is_open=True)
            )
            await db_session.commit()
    finally:
        await db_session.execute(delete(Order).where(Order.user_id.in_(created)))
        await db_session.execute(delete(User).where(User.id.in_(created)))
        await db_session.commit()
