"""Context-aware meal suggestions (IST time-of-day + distinct weather picks)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_user
from app.db.models import Dish, Restaurant, User
from app.db.session import get_db
from app.domain.eta import calculate_eta_minutes
from app.guardrails.allergens import check_allergens_allowed
from app.guardrails.diet import check_diet_allowed

router = APIRouter(prefix="/api/context", tags=["context"])

IST = timezone(timedelta(hours=5, minutes=30))
SUGGESTION_LIMIT = 4

_HOT_TERMS: tuple[str, ...] = (
    "lassi",
    "shake",
    "juice",
    "ice cream",
    "cold",
    "salad",
    "raita",
    "idli",
    "dosa",
    "bowl",
    "drink",
)

_COLD_TERMS: tuple[str, ...] = (
    "soup",
    "noodles",
    "momos",
    "masala",
    "dal",
    "paratha",
    "biryani",
    "curry",
    "chai",
    "coffee",
)

_RAINY_TERMS: tuple[str, ...] = (
    "chaat",
    "bhature",
    "samosa",
    "pakora",
    "noodles",
    "manchurian",
    "biryani",
)


def _resolve_meal_period(hour_ist: int) -> tuple[str, dict[str, Any]]:
    if 6 <= hour_ist < 11:
        return "breakfast", {"cuisine": "South Indian", "max_eta_minutes": 35}
    if 11 <= hour_ist < 16:
        return "lunch", {"cuisine": "North Indian", "min_rating": 3.8}
    if 16 <= hour_ist < 19:
        return "snacks", {"cuisine": "Street Food", "max_price": 300}
    if 19 <= hour_ist < 23:
        return "dinner", {"cuisine": "Biryani", "min_rating": 3.8}
    return "late_night", {"max_eta_minutes": 30, "max_price": 400}


def _normalize_weather(weather: str | None) -> str:
    w = (weather or "clear").strip().lower()
    if w in {"rain", "rainy", "monsoon", "storm"}:
        return "rainy"
    if w in {"hot", "sunny", "summer"}:
        return "hot"
    if w in {"cold", "chilly", "winter"}:
        return "cold"
    return "clear"


def _has_term(name: str, terms: tuple[str, ...]) -> bool:
    low = name.lower()
    return any(term in low for term in terms)


def _weather_sort_key(
    weather: str,
    period_cuisine: str | None,
    dish: Dish,
    restaurant: Restaurant,
    eta_mins: int,
) -> tuple[Any, ...]:
    name = dish.name
    spice = int(dish.spice_level)
    rating = float(dish.rating)
    price = int(dish.price)

    if weather == "hot":
        is_cool_term = _has_term(name, _HOT_TERMS)
        is_mild = spice <= 1
        if is_mild and is_cool_term:
            tier = 0
        elif is_mild:
            tier = 1
        elif is_cool_term:
            tier = 2
        else:
            tier = 3
        return (tier, -rating, spice, price, eta_mins, dish.id)

    if weather == "cold":
        is_warm_term = _has_term(name, _COLD_TERMS)
        is_warm_spice = spice >= 2
        if is_warm_term and is_warm_spice:
            tier = 0
        elif is_warm_term:
            tier = 1
        elif is_warm_spice:
            tier = 2
        else:
            tier = 3
        # Order cold picks distinct from clear/rainy by favouring warm terms first
        # and mid-spice hearty dishes rather than pure extreme spice.
        return (tier, -rating, abs(spice - 2), price, eta_mins, dish.id)

    if weather == "rainy":
        is_comfort = _has_term(name, _RAINY_TERMS)
        is_spicy = spice >= 3
        if is_comfort and is_spicy:
            tier = 0
        elif is_spicy:
            tier = 1
        elif is_comfort:
            tier = 2
        else:
            tier = 3
        return (tier, -spice, -rating, price, eta_mins, dish.id)

    # clear: top-rated safe dishes for the current IST meal period.
    cuisine_match = (
        0
        if period_cuisine and period_cuisine.lower() in restaurant.cuisine.lower()
        else 1
    )
    return (cuisine_match, -rating, eta_mins, price, dish.id)


def _select_diverse(
    ranked: list[tuple[tuple[Any, ...], Dish, Restaurant, int]],
    limit: int,
) -> list[tuple[Dish, Restaurant, int]]:
    picked: list[tuple[Dish, Restaurant, int]] = []
    used_dishes: set[str] = set()
    used_names: set[str] = set()
    used_restaurants: set[str] = set()

    # Pass 1: distinct restaurant AND distinct dish name.
    for _, dish, rest, eta in ranked:
        base_name = dish.name.split("(")[0].strip().lower()
        if rest.id in used_restaurants or base_name in used_names:
            continue
        picked.append((dish, rest, eta))
        used_dishes.add(dish.id)
        used_names.add(base_name)
        used_restaurants.add(rest.id)
        if len(picked) >= limit:
            return picked

    # Pass 2: allow repeated restaurant if needed, still prefer distinct names.
    for _, dish, rest, eta in ranked:
        base_name = dish.name.split("(")[0].strip().lower()
        if dish.id in used_dishes or base_name in used_names:
            continue
        picked.append((dish, rest, eta))
        used_dishes.add(dish.id)
        used_names.add(base_name)
        if len(picked) >= limit:
            return picked

    # Pass 3: fill remaining slots with any safe dish.
    for _, dish, rest, eta in ranked:
        if dish.id in used_dishes:
            continue
        picked.append((dish, rest, eta))
        used_dishes.add(dish.id)
        if len(picked) >= limit:
            return picked

    return picked


def _build_filters_summary(
    weather: str, base_filters: dict[str, Any], user_budget: int | None
) -> dict[str, Any]:
    summary: dict[str, Any] = dict(base_filters)
    if user_budget is not None:
        summary["max_price"] = (
            min(int(summary["max_price"]), int(user_budget))
            if "max_price" in summary
            else int(user_budget)
        )
    if weather == "hot":
        summary["max_spice"] = 1
        summary["keywords"] = list(_HOT_TERMS)
    elif weather == "cold":
        summary["min_spice"] = 2
        summary["keywords"] = list(_COLD_TERMS)
    elif weather == "rainy":
        summary["min_spice"] = 3
        summary["keywords"] = list(_RAINY_TERMS)
    return summary


@router.get("/suggestions")
async def get_context_suggestions(
    weather: str | None = Query(default="clear"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return 3–4 real, distinct, safe dish picks tailored to IST time and weather."""
    now_ist = datetime.now(IST)
    period, base_filters = _resolve_meal_period(now_ist.hour)
    weather_label = _normalize_weather(weather)
    period_cuisine = base_filters.get("cuisine")
    filters_applied = _build_filters_summary(
        weather_label, base_filters, current_user.default_budget
    )

    rows = (
        await db.execute(
            select(Dish, Restaurant)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(
                Restaurant.city == current_user.city,
                Restaurant.is_open.is_(True),
            )
        )
    ).all()

    notes: list[str] = []
    safe_candidates: list[tuple[tuple[Any, ...], Dish, Restaurant, int]] = []
    budget_cap = (
        int(current_user.default_budget)
        if current_user.default_budget is not None
        else None
    )

    for dish, rest in rows:
        if budget_cap is not None and int(dish.price) > budget_cap:
            continue
        diet_ok, _ = check_diet_allowed(
            current_user.diet, dish.veg_type, bool(dish.jain_friendly)
        )
        if not diet_ok:
            continue
        alg_ok, _, _ = check_allergens_allowed(
            current_user.allergens, dish.allergens, dish.veg_type
        )
        if not alg_ok:
            continue

        eta = calculate_eta_minutes(
            int(dish.prep_minutes),
            float(rest.lat),
            float(rest.lng),
            float(current_user.lat),
            float(current_user.lng),
        )
        key = _weather_sort_key(weather_label, period_cuisine, dish, rest, eta)
        safe_candidates.append((key, dish, rest, eta))

    safe_candidates.sort(key=lambda item: item[0])
    selected = _select_diverse(safe_candidates, SUGGESTION_LIMIT)

    suggestions: list[dict[str, Any]] = []
    restaurants_compat: list[dict[str, Any]] = []
    seen_rest_ids: set[str] = set()

    for dish, rest, eta in selected:
        item = {
            "dish_id": dish.id,
            "dish_name": dish.name,
            "restaurant_id": rest.id,
            "restaurant_name": rest.name,
            "cuisine": rest.cuisine,
            "price": int(dish.price),
            "spice_level": int(dish.spice_level),
            "rating": float(dish.rating),
            "eta_mins": eta,
            "prompt": f"Order {dish.name} from {rest.name}",
        }
        suggestions.append(item)
        if rest.id not in seen_rest_ids:
            seen_rest_ids.add(rest.id)
            restaurants_compat.append(
                {
                    "id": rest.id,
                    "name": rest.name,
                    "cuisine": rest.cuisine,
                    "rating": float(rest.rating),
                    "eta_minutes": eta,
                    "dishes": [
                        {
                            "dish_id": dish.id,
                            "name": dish.name,
                            "price": int(dish.price),
                            "spice_level": int(dish.spice_level),
                            "allergens": list(dish.allergens or []),
                        }
                    ],
                }
            )

    if not suggestions:
        notes.append(
            f"No open safe dishes found in {current_user.city} matching your diet, allergens, and budget."
        )

    return {
        "ok": True,
        "ist_time": now_ist.isoformat(),
        "meal_period": period,
        "weather": weather_label,
        "filters_applied": filters_applied,
        "suggestions": suggestions,
        "restaurants": restaurants_compat,
        "notes": notes,
    }
