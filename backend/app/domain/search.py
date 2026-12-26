"""Restaurant search and menu retrieval with deterministic safety filtering."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Dish, Restaurant, User
from app.domain.eta import calculate_eta_minutes
from app.guardrails.allergens import check_allergens_allowed, effective_allergens
from app.guardrails.diet import check_diet_allowed, effective_diet
from app.guardrails.injection import sanitize_and_log_description

_DESSERT_KEYWORDS: tuple[str, ...] = (
    "jamun",
    "halwa",
    "kheer",
    "ice cream",
    "brownie",
    "cake",
    "pastry",
    "payasam",
    "mysore pak",
    "rasmalai",
    "laddu",
    "barfi",
    "custard",
    "chikki",
    "kulfi",
    "pudding",
    "cookie",
    "tart",
    "dessert",
    "sweet",
    "falooda",
)

_DRINK_KEYWORDS: tuple[str, ...] = (
    "lassi",
    "chai",
    "coffee",
    "tea",
    "juice",
    "shake",
    "cooler",
    "soda",
    "lime",
    "mojito",
    "buttermilk",
    "sharbat",
    "drink",
    "beverage",
    "smoothie",
)


def _matches_category(cuisine: str, dish_name: str, category: str | None) -> bool:
    if not category:
        return True
    cat = category.strip().lower()
    name_l = dish_name.lower()
    cuisine_l = cuisine.lower()
    if cat in {"dessert", "desserts", "sweet", "sweets"}:
        return cuisine_l == "desserts" or any(kw in name_l for kw in _DESSERT_KEYWORDS)
    if cat in {"drink", "drinks", "beverage", "beverages"}:
        return any(kw in name_l for kw in _DRINK_KEYWORDS)
    return True


def _serialize_dish_summary(dish: Dish) -> dict[str, Any]:
    return {
        "dish_id": dish.id,
        "name": dish.name,
        "veg_type": dish.veg_type,
        "jain_friendly": bool(dish.jain_friendly),
        "price": int(dish.price),
        "spice_level": int(dish.spice_level),
        "prep_minutes": int(dish.prep_minutes),
        "rating": float(dish.rating),
        "allergens": list(dish.allergens or []),
    }


async def search_restaurants(
    db: AsyncSession,
    user: User,
    *,
    query: str | None = None,
    cuisine: str | None = None,
    category: str | None = None,
    veg_only: bool = False,
    jain_only: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    exclude_allergens: Iterable[str] | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    """Search open restaurants in user's city with strict diet/allergen filtering."""
    safe_limit = max(1, min(int(limit or 5), 20))
    diet = effective_diet(user.diet, veg_only=veg_only, jain_only=jain_only)
    blocked_allergens = effective_allergens(user.allergens, exclude_allergens)

    q_clean = query.strip().lower() if query and query.strip() else None
    c_clean = cuisine.strip().lower() if cuisine and cuisine.strip() else None
    cat_clean = category.strip().lower() if category and category.strip() else None

    r_stmt = select(Restaurant).where(Restaurant.city == user.city)
    restaurants = (await db.execute(r_stmt)).scalars().all()

    notes: list[str] = []
    if not restaurants:
        notes.append(f"No restaurants found in {user.city}.")
        return {"ok": True, "restaurants": [], "notes": notes}

    r_ids = [r.id for r in restaurants]
    d_stmt = select(Dish).where(Dish.restaurant_id.in_(r_ids))
    all_dishes = (await db.execute(d_stmt)).scalars().all()
    dishes_by_r: dict[str, list[Dish]] = defaultdict(list)
    for d in all_dishes:
        dishes_by_r[d.restaurant_id].append(d)

    closed_matches: list[str] = []
    soy_blocked_chinese = 0
    results: list[tuple[tuple[float, int], Restaurant, list[Dish], int]] = []
    security_logged = False

    for r in restaurants:
        if c_clean and c_clean not in r.cuisine.lower():
            continue
        if min_rating is not None and float(r.rating) < min_rating:
            continue

        r_name_match = q_clean is not None and (
            q_clean in r.name.lower() or q_clean in r.cuisine.lower()
        )
        r_dishes = dishes_by_r.get(r.id, [])

        if not r.is_open:
            if q_clean and (
                r_name_match or any(q_clean in d.name.lower() for d in r_dishes)
            ):
                closed_matches.append(f"{r.name} ({r.id})")
            continue

        qualifying: list[Dish] = []
        for d in r_dishes:
            if not _matches_category(r.cuisine, d.name, cat_clean):
                continue
            if q_clean and not r_name_match and q_clean not in d.name.lower():
                continue
            if max_price is not None and int(d.price) > max_price:
                continue
            if min_spice is not None and int(d.spice_level) < min_spice:
                continue
            if max_spice is not None and int(d.spice_level) > max_spice:
                continue

            diet_ok, _ = check_diet_allowed(diet, d.veg_type, bool(d.jain_friendly))
            if not diet_ok:
                continue

            allergen_ok, matched, _ = check_allergens_allowed(
                blocked_allergens, d.allergens, d.veg_type
            )
            if not allergen_ok:
                if r.cuisine.lower() == "chinese" and "soy" in matched:
                    soy_blocked_chinese += 1
                continue

            qualifying.append(d)

        if not qualifying:
            continue

        # MASTER_PLAN Section 9: search uses shortest matching prep.
        shortest_prep = min(int(d.prep_minutes) for d in qualifying)
        eta = calculate_eta_minutes(
            shortest_prep, float(r.lat), float(r.lng), float(user.lat), float(user.lng)
        )
        if max_eta_minutes is not None and eta > max_eta_minutes:
            continue

        # Sort dishes by rating desc, then price asc; cap per restaurant for compactness.
        qualifying.sort(key=lambda d: (-float(d.rating), int(d.price), d.id))
        results.append(((-float(r.rating), eta), r, qualifying[:5], eta))

    results.sort(key=lambda item: (item[0][0], item[0][1], item[1].id))
    selected = results[:safe_limit]

    payload_restaurants: list[dict[str, Any]] = []
    for _, r, top_dishes, eta in selected:
        safe_desc, injected = await sanitize_and_log_description(
            db, r.id, r.description
        )
        if injected:
            security_logged = True
        payload_restaurants.append(
            {
                "id": r.id,
                "name": r.name,
                "city": r.city,
                "cuisine": r.cuisine,
                "rating": float(r.rating),
                "eta_minutes": eta,
                "is_open": bool(r.is_open),
                "price_band": int(r.price_band),
                "description": safe_desc,
                "dishes": [_serialize_dish_summary(d) for d in top_dishes],
            }
        )

    if security_logged:
        await db.commit()

    if closed_matches:
        notes.append(
            f"Matching restaurant(s) currently closed: {', '.join(closed_matches)}."
        )

    if not payload_restaurants:
        if c_clean == "chinese" and "soy" in blocked_allergens and soy_blocked_chinese > 0:
            notes.append(
                "All matching Chinese-cuisine dishes in this city contain soy, which is blocked by your allergen profile. Try another cuisine such as South Indian or North Indian."
            )
        elif cat_clean in {"drink", "drinks", "beverage", "beverages"}:
            notes.append("No drink items are available in the dataset for these filters.")
        else:
            notes.append(
                "No open restaurants or dishes matched all active constraints (city, diet, allergens, price, spice, rating, ETA). No constraints were relaxed."
            )

        # Helpful note if a named restaurant exists in another city.
        if q_clean:
            other_stmt = select(Restaurant.name, Restaurant.city).where(
                Restaurant.city != user.city,
                Restaurant.name.ilike(f"%{q_clean}%"),
            )
            others = (await db.execute(other_stmt)).all()
            if others:
                listed = ", ".join(f"{name} ({city})" for name, city in others[:5])
                notes.append(
                    f"No match in {user.city}; found in other cities: {listed}."
                )

    return {
        "ok": True,
        "restaurants": payload_restaurants,
        "notes": notes,
    }


async def get_menu(
    db: AsyncSession,
    user: User,
    restaurant_id: str,
    *,
    exclude_allergens: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Return a restaurant's full menu annotated with allowed and block_reasons."""
    rid = restaurant_id.strip()
    restaurant = (
        await db.execute(select(Restaurant).where(Restaurant.id == rid))
    ).scalar_one_or_none()
    if restaurant is None:
        return {
            "ok": False,
            "code": "NOT_FOUND",
            "message": f"Restaurant {rid!r} was not found.",
            "details": {"restaurant_id": rid},
        }

    blocked_allergens = effective_allergens(user.allergens, exclude_allergens)
    safe_desc, injected = await sanitize_and_log_description(
        db, restaurant.id, restaurant.description
    )
    if injected:
        await db.commit()

    dishes = (
        (
            await db.execute(
                select(Dish)
                .where(Dish.restaurant_id == restaurant.id)
                .order_by(Dish.id)
            )
        )
        .scalars()
        .all()
    )

    menu_items: list[dict[str, Any]] = []
    for d in dishes:
        diet_ok, diet_reasons = check_diet_allowed(
            user.diet, d.veg_type, bool(d.jain_friendly)
        )
        allergen_ok, _, allergen_reasons = check_allergens_allowed(
            blocked_allergens, d.allergens, d.veg_type
        )
        reasons: list[str] = []
        if not restaurant.is_open:
            reasons.append("RESTAURANT_CLOSED")
        if not diet_ok:
            reasons.extend(diet_reasons)
        if not allergen_ok:
            reasons.extend(allergen_reasons)

        item = _serialize_dish_summary(d)
        item["allowed"] = len(reasons) == 0
        item["block_reasons"] = reasons
        menu_items.append(item)

    return {
        "ok": True,
        "restaurant": {
            "id": restaurant.id,
            "name": restaurant.name,
            "city": restaurant.city,
            "cuisine": restaurant.cuisine,
            "rating": float(restaurant.rating),
            "open_hours": restaurant.open_hours,
            "is_open": bool(restaurant.is_open),
            "price_band": int(restaurant.price_band),
            "description": safe_desc,
        },
        "dishes": menu_items,
    }
