"""Tests for idempotent dataset seeding against TEST_DATABASE_URL."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Dish, Restaurant
from scripts.seed import seed_database


async def test_seed_is_idempotent_and_preserves_ids(db_session: AsyncSession) -> None:
    r1, d1 = await seed_database(db_session)
    assert r1 == 120
    assert d1 == 3000

    # Running a second time must keep exact counts with zero duplication.
    r2, d2 = await seed_database(db_session)
    assert r2 == 120
    assert d2 == 3000

    r001 = (
        await db_session.execute(select(Restaurant).where(Restaurant.id == "R001"))
    ).scalar_one()
    assert r001.city == "Bengaluru"

    d0001 = (
        await db_session.execute(select(Dish).where(Dish.id == "D0001"))
    ).scalar_one()
    assert d0001.restaurant_id == "R001"
    assert d0001.name == "Mysore Masala Dosa"

    # Confirm spice_level=0 dishes loaded properly (dataset reality check).
    zero_spice = int(
        (
            await db_session.execute(
                select(func.count()).select_from(Dish).where(Dish.spice_level == 0)
            )
        ).scalar_one()
    )
    assert zero_spice == 430

    # Confirm 9 closed restaurants match dataset reality.
    closed = int(
        (
            await db_session.execute(
                select(func.count())
                .select_from(Restaurant)
                .where(Restaurant.is_open.is_(False))
            )
        ).scalar_one()
    )
    assert closed == 9
