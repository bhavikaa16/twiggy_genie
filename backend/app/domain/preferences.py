"""Preference memory helper: find a user's most frequent past order."""

from __future__ import annotations

import uuid
from collections import Counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Order, OrderItem, Restaurant


async def get_most_frequent_order(
    db: AsyncSession, user_id: uuid.UUID
) -> dict[str, Any] | None:
    """Return the user's most frequent non-cancelled past order pattern, or None."""
    orders = (
        (
            await db.execute(
                select(Order)
                .where(Order.user_id == user_id, Order.cancelled_at.is_(None))
                .order_by(Order.placed_at.desc())
            )
        )
        .scalars()
        .all()
    )
    if not orders:
        return None

    order_ids = [o.id for o in orders]
    items = (
        (
            await db.execute(
                select(OrderItem).where(OrderItem.order_id.in_(order_ids))
            )
        )
        .scalars()
        .all()
    )

    items_by_order: dict[uuid.UUID, list[OrderItem]] = {}
    for item in items:
        items_by_order.setdefault(item.order_id, []).append(item)

    pattern_counts: Counter[tuple[str, tuple[tuple[str, int], ...]]] = Counter()
    pattern_names: dict[tuple[str, tuple[tuple[str, int], ...]], list[dict[str, Any]]] = {}

    for o in orders:
        o_items = sorted(items_by_order.get(o.id, []), key=lambda x: x.dish_id)
        if not o_items:
            continue
        signature = (o.restaurant_id, tuple((i.dish_id, int(i.quantity)) for i in o_items))
        pattern_counts[signature] += 1
        if signature not in pattern_names:
            pattern_names[signature] = [
                {"dish_id": i.dish_id, "name": i.name, "quantity": int(i.quantity)}
                for i in o_items
            ]

    if not pattern_counts:
        return None

    best_sig, count = pattern_counts.most_common(1)[0]
    restaurant_id = best_sig[0]
    restaurant = (
        await db.execute(select(Restaurant).where(Restaurant.id == restaurant_id))
    ).scalar_one_or_none()

    return {
        "restaurant_id": restaurant_id,
        "restaurant_name": restaurant.name if restaurant else restaurant_id,
        "count": count,
        "items": pattern_names[best_sig],
    }
