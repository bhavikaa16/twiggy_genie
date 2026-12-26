"""Context-aware meal suggestions (IST time-of-day + simulated weather)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_user
from app.db.models import User
from app.db.session import get_db
from app.domain.search import search_restaurants

router = APIRouter(prefix="/api/context", tags=["context"])

IST = timezone(timedelta(hours=5, minutes=30))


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


def _apply_weather_filters(
    weather: str | None, filters: dict[str, Any]
) -> tuple[str, dict[str, Any]]:
    w = (weather or "clear").strip().lower()
    updated = dict(filters)
    if w in {"rain", "rainy", "monsoon", "storm"}:
        updated["min_spice"] = max(int(updated.get("min_spice", 0)), 3)
        return "rainy", updated
    if w in {"hot", "sunny", "summer"}:
        updated["max_spice"] = min(int(updated.get("max_spice", 5)), 2)
        updated["cuisine"] = "Healthy"
        return "hot", updated
    if w in {"cold", "chilly", "winter"}:
        updated["min_spice"] = max(int(updated.get("min_spice", 0)), 2)
        return "cold", updated
    return "clear", updated


@router.get("/suggestions")
async def get_context_suggestions(
    weather: str | None = Query(default="clear"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return time-of-day (IST) and weather-aware suggestions filtered by user safety rules."""
    now_ist = datetime.now(IST)
    period, base_filters = _resolve_meal_period(now_ist.hour)
    weather_label, filters = _apply_weather_filters(weather, base_filters)

    results = await search_restaurants(db, current_user, limit=3, **filters)
    return {
        "ok": True,
        "ist_time": now_ist.isoformat(),
        "meal_period": period,
        "weather": weather_label,
        "filters_applied": filters,
        "restaurants": results["restaurants"],
        "notes": results["notes"],
    }
