"""Idempotent bulk seeder for Twiggy Genie dataset (120 restaurants, 3,000 dishes).

Usage (from backend/):
    python -m scripts.seed
"""

from __future__ import annotations

import asyncio
import json
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import configure_event_loop, get_settings
from app.db.models import Dish, Restaurant
from app.db.session import create_engine_for_url

BATCH_SIZE = 500


async def seed_database(
    session: AsyncSession,
    data_dir: Path | None = None,
) -> tuple[int, int]:
    """Upsert restaurants and dishes preserving exact dataset IDs (R001, D0001).

    Returns (restaurant_count, dish_count) present in the database after seeding.
    """
    base_dir = data_dir if data_dir is not None else get_settings().data_dir
    restaurants_path = base_dir / "restaurants.json"
    dishes_path = base_dir / "dishes.json"

    with restaurants_path.open(encoding="utf-8") as f:
        raw_restaurants = json.load(f)
    with dishes_path.open(encoding="utf-8") as f:
        raw_dishes = json.load(f)

    restaurant_rows = [
        {
            "id": str(r["id"]),
            "name": str(r["name"]),
            "city": str(r["city"]),
            "cuisine": str(r["cuisine"]),
            "description": str(r["description"]),
            "lat": float(r["lat"]),
            "lng": float(r["lng"]),
            "rating": Decimal(str(r["rating"])),
            "open_hours": str(r["open_hours"]),
            "is_open": bool(r["is_open"]),
            "price_band": int(r["price_band"]),
        }
        for r in raw_restaurants
    ]

    r_stmt = insert(Restaurant).values(restaurant_rows)
    r_stmt = r_stmt.on_conflict_do_update(
        index_elements=[Restaurant.id],
        set_={
            "name": r_stmt.excluded.name,
            "city": r_stmt.excluded.city,
            "cuisine": r_stmt.excluded.cuisine,
            "description": r_stmt.excluded.description,
            "lat": r_stmt.excluded.lat,
            "lng": r_stmt.excluded.lng,
            "rating": r_stmt.excluded.rating,
            "open_hours": r_stmt.excluded.open_hours,
            "is_open": r_stmt.excluded.is_open,
            "price_band": r_stmt.excluded.price_band,
        },
    )
    await session.execute(r_stmt)

    dish_rows = [
        {
            "id": str(d["id"]),
            "restaurant_id": str(d["restaurant_id"]),
            "name": str(d["name"]),
            "veg_type": str(d["veg_type"]),
            "jain_friendly": bool(d["jain_friendly"]),
            "spice_level": int(d["spice_level"]),
            "allergens": [str(a) for a in (d.get("allergens") or [])],
            "price": int(d["price"]),
            "prep_minutes": int(d["prep_minutes"]),
            "rating": Decimal(str(d["rating"])),
        }
        for d in raw_dishes
    ]

    for start in range(0, len(dish_rows), BATCH_SIZE):
        chunk = dish_rows[start : start + BATCH_SIZE]
        d_stmt = insert(Dish).values(chunk)
        d_stmt = d_stmt.on_conflict_do_update(
            index_elements=[Dish.id],
            set_={
                "restaurant_id": d_stmt.excluded.restaurant_id,
                "name": d_stmt.excluded.name,
                "veg_type": d_stmt.excluded.veg_type,
                "jain_friendly": d_stmt.excluded.jain_friendly,
                "spice_level": d_stmt.excluded.spice_level,
                "allergens": d_stmt.excluded.allergens,
                "price": d_stmt.excluded.price,
                "prep_minutes": d_stmt.excluded.prep_minutes,
                "rating": d_stmt.excluded.rating,
            },
        )
        await session.execute(d_stmt)

    await session.commit()

    r_count = int(
        (await session.execute(select(func.count()).select_from(Restaurant))).scalar_one()
    )
    d_count = int(
        (await session.execute(select(func.count()).select_from(Dish))).scalar_one()
    )
    return r_count, d_count


async def _main() -> None:
    settings = get_settings()
    engine = create_engine_for_url(settings.database_url_direct_async)
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            r_count, d_count = await seed_database(session, settings.data_dir)
            print(f"Seed complete: restaurants={r_count}, dishes={d_count}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    configure_event_loop()
    asyncio.run(_main())
