"""Transactional order placement, tracking, listing, and cancellation."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    CartItem,
    ChatSession,
    Confirmation,
    Dish,
    Order,
    OrderItem,
    Restaurant,
    User,
)
from app.domain.cart import compute_cart_hash, lock_or_create_cart
from app.domain.eta import calculate_eta_minutes
from app.domain.preview import hash_confirmation_id
from app.domain.simulator import (
    build_order_timeline,
    compute_order_status,
    is_order_cancellable,
)
from app.guardrails.allergens import check_allergens_allowed
from app.guardrails.budget import evaluate_high_value
from app.guardrails.diet import check_diet_allowed


async def place_order(
    db: AsyncSession,
    user: User,
    *,
    confirmation_id: str,
    confirm_high_value: bool = False,
) -> dict[str, Any]:
    """Place an order atomically inside a single PostgreSQL transaction.

    Locking & validation sequence (MASTER_PLAN.md Section 8):
      1) Lock user's cart row (FOR UPDATE).
      2) Load confirmation by SHA-256 hash (FOR UPDATE).
      3) Verify owner, unused, not invalidated, unexpired.
      4) Recompute canonical cart_hash and verify exact match.
      5) Re-check restaurant is_open, diet, and allergens.
      6) Verify high-value flag; if missing, keep confirmation usable and refuse.
      7) Insert order + order_items, mark confirmation used, clear cart, commit.
    """
    raw_id = (confirmation_id or "").strip()
    if not raw_id:
        return {
            "ok": False,
            "code": "CONFIRMATION_INVALID",
            "message": "confirmation_id is required.",
            "details": {},
        }

    cart = await lock_or_create_cart(db, user.id)
    id_hash = hash_confirmation_id(raw_id)

    confirmation = (
        await db.execute(
            select(Confirmation)
            .where(Confirmation.id_hash == id_hash)
            .with_for_update()
        )
    ).scalar_one_or_none()

    if confirmation is None or confirmation.user_id != user.id:
        await db.rollback()
        return {
            "ok": False,
            "code": "CONFIRMATION_INVALID",
            "message": "Confirmation token is invalid.",
            "details": {},
        }
    if confirmation.used_at is not None:
        await db.rollback()
        return {
            "ok": False,
            "code": "CONFIRMATION_USED",
            "message": "This confirmation token has already been used.",
            "details": {},
        }
    if confirmation.invalidated_at is not None:
        await db.rollback()
        return {
            "ok": False,
            "code": "CONFIRMATION_INVALID",
            "message": "This confirmation token was invalidated by a newer preview or cart change.",
            "details": {},
        }

    now = datetime.now(timezone.utc)
    expires_at = confirmation.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= now:
        await db.rollback()
        return {
            "ok": False,
            "code": "CONFIRMATION_EXPIRED",
            "message": "This confirmation token has expired. Please preview the order again.",
            "details": {},
        }

    rows = (
        await db.execute(
            select(CartItem, Dish, Restaurant)
            .join(Dish, CartItem.dish_id == Dish.id)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(CartItem.user_id == user.id)
            .order_by(CartItem.dish_id)
        )
    ).all()

    if not rows:
        await db.rollback()
        return {
            "ok": False,
            "code": "EMPTY_CART",
            "message": "Cart is empty.",
            "details": {},
        }

    restaurant = rows[0][2]
    items_for_hash: list[dict[str, Any]] = []
    total = 0
    longest_prep = 0

    for ci, dish, dish_rest in rows:
        if dish_rest.id != restaurant.id:
            await db.rollback()
            return {
                "ok": False,
                "code": "CART_CHANGED",
                "message": "Cart restaurant changed after preview. Please preview again.",
                "details": {},
            }
        unit_price = int(dish.price)
        qty = int(ci.quantity)
        total += unit_price * qty
        longest_prep = max(longest_prep, int(dish.prep_minutes))
        items_for_hash.append(
            {
                "dish_id": dish.id,
                "name": dish.name,
                "unit_price": unit_price,
                "quantity": qty,
            }
        )

    delivery_address = user.address or f"{user.city} (city centre)"
    current_hash = compute_cart_hash(
        restaurant.id,
        items_for_hash,
        total,
        delivery_address,
        float(user.lat),
        float(user.lng),
    )
    if current_hash != confirmation.cart_hash:
        await db.rollback()
        return {
            "ok": False,
            "code": "CART_CHANGED",
            "message": "Cart or delivery details changed since preview. Please preview again.",
            "details": {},
        }

    # Re-verify safety guards at placement time.
    if not restaurant.is_open:
        payload = {
            "ok": False,
            "code": "RESTAURANT_CLOSED",
            "message": f"{restaurant.name} ({restaurant.id}) is currently closed.",
            "details": {"restaurant_id": restaurant.id},
        }
        await db.rollback()
        return payload

    for _, dish, _ in rows:
        diet_ok, diet_reasons = check_diet_allowed(
            user.diet, dish.veg_type, bool(dish.jain_friendly)
        )
        if not diet_ok:
            payload = {
                "ok": False,
                "code": "DIET_BLOCKED",
                "message": f"{dish.name} is blocked by your {user.diet} diet.",
                "details": {"dish_id": dish.id, "reasons": diet_reasons},
            }
            await db.rollback()
            return payload
        allergen_ok, matched, allergen_reasons = check_allergens_allowed(
            user.allergens, dish.allergens, dish.veg_type
        )
        if not allergen_ok:
            payload = {
                "ok": False,
                "code": "ALLERGEN_BLOCKED",
                "message": f"{dish.name} contains blocked allergen(s): {', '.join(matched)}.",
                "details": {
                    "dish_id": dish.id,
                    "allergens": matched,
                    "reasons": allergen_reasons,
                },
            }
            await db.rollback()
            return payload

    hv_now, hv_reasons = evaluate_high_value(total, user.default_budget)
    requires_hv = bool(confirmation.requires_high_value or hv_now)
    if requires_hv and not confirm_high_value:
        # Leave confirmation unused and valid so the user can resubmit with confirm_high_value=true.
        await db.rollback()
        return {
            "ok": False,
            "code": "HIGH_VALUE_NOT_CONFIRMED",
            "message": "High-value or over-budget order requires confirm_high_value=true.",
            "details": {"total": total, "reasons": hv_reasons},
        }

    eta = calculate_eta_minutes(
        longest_prep,
        float(restaurant.lat),
        float(restaurant.lng),
        float(user.lat),
        float(user.lng),
    )

    order = Order(
        user_id=user.id,
        restaurant_id=restaurant.id,
        confirmation_hash=confirmation.id_hash,
        total=total,
        delivery_address=delivery_address,
        eta_minutes=eta,
        placed_at=now,
        cancelled_at=None,
    )
    db.add(order)
    await db.flush()

    for item in items_for_hash:
        db.add(
            OrderItem(
                order_id=order.id,
                dish_id=item["dish_id"],
                name=item["name"],
                unit_price=item["unit_price"],
                quantity=item["quantity"],
            )
        )

    confirmation.used_at = now
    await db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    cart.restaurant_id = None
    cart.updated_at = now
    await db.execute(
        update(ChatSession)
        .where(ChatSession.user_id == user.id)
        .values(pending_confirmation_id=None, pending_requires_high_value=None)
    )
    await db.commit()

    return {
        "ok": True,
        "order_id": str(order.id),
        "status": "PLACED",
        "total": total,
        "eta_minutes": eta,
        "delivery_address": delivery_address,
    }


def _parse_order_uuid(order_id: str | uuid.UUID) -> uuid.UUID | None:
    if isinstance(order_id, uuid.UUID):
        return order_id
    try:
        return uuid.UUID(str(order_id).strip())
    except ValueError:
        return None


async def _serialize_order(db: AsyncSession, order: Order) -> dict[str, Any]:
    restaurant = (
        await db.execute(select(Restaurant).where(Restaurant.id == order.restaurant_id))
    ).scalar_one_or_none()
    items = (
        (
            await db.execute(
                select(OrderItem)
                .where(OrderItem.order_id == order.id)
                .order_by(OrderItem.dish_id)
            )
        )
        .scalars()
        .all()
    )
    status = compute_order_status(order.placed_at, order.cancelled_at)
    return {
        "id": str(order.id),
        "order_id": str(order.id),
        "restaurant": {
            "id": order.restaurant_id,
            "name": restaurant.name if restaurant else order.restaurant_id,
            "city": restaurant.city if restaurant else None,
        },
        "items": [
            {
                "dish_id": i.dish_id,
                "name": i.name,
                "unit_price": int(i.unit_price),
                "quantity": int(i.quantity),
                "subtotal": int(i.unit_price) * int(i.quantity),
            }
            for i in items
        ],
        "total": int(order.total),
        "delivery_address": order.delivery_address,
        "eta_minutes": int(order.eta_minutes),
        "status": status,
        "timeline": build_order_timeline(order.placed_at, order.cancelled_at),
        "placed_at": order.placed_at.isoformat(),
        "cancelled_at": order.cancelled_at.isoformat() if order.cancelled_at else None,
    }


async def list_orders(db: AsyncSession, user: User) -> list[dict[str, Any]]:
    orders = (
        (
            await db.execute(
                select(Order)
                .where(Order.user_id == user.id)
                .order_by(Order.placed_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return [await _serialize_order(db, o) for o in orders]


async def get_order(
    db: AsyncSession, user: User, order_id: str | uuid.UUID
) -> dict[str, Any] | None:
    """Return an order strictly owned by user; None otherwise (for 404 isolation)."""
    oid = _parse_order_uuid(order_id)
    if oid is None:
        return None
    order = (
        await db.execute(
            select(Order).where(Order.id == oid, Order.user_id == user.id)
        )
    ).scalar_one_or_none()
    if order is None:
        return None
    return await _serialize_order(db, order)


async def track_order(
    db: AsyncSession, user: User, order_id: str | uuid.UUID
) -> dict[str, Any]:
    """Track an order strictly owned by user."""
    data = await get_order(db, user, order_id)
    if data is None:
        return {
            "ok": False,
            "code": "NOT_FOUND",
            "message": f"Order {order_id!r} was not found.",
            "details": {"order_id": str(order_id)},
        }
    return {
        "ok": True,
        "order_id": data["order_id"],
        "status": data["status"],
        "timeline": data["timeline"],
        "eta_minutes": data["eta_minutes"],
    }


async def cancel_order(
    db: AsyncSession, user: User, order_id: str | uuid.UUID
) -> dict[str, Any]:
    """Cancel an order strictly owned by user if still in PLACED or ACCEPTED."""
    oid = _parse_order_uuid(order_id)
    if oid is None:
        return {
            "ok": False,
            "code": "NOT_FOUND",
            "message": f"Order {order_id!r} was not found.",
            "details": {"order_id": str(order_id)},
        }

    order = (
        await db.execute(
            select(Order)
            .where(Order.id == oid, Order.user_id == user.id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if order is None:
        return {
            "ok": False,
            "code": "NOT_FOUND",
            "message": f"Order {order_id!r} was not found.",
            "details": {"order_id": str(order_id)},
        }

    if not is_order_cancellable(order.placed_at, order.cancelled_at):
        status = compute_order_status(order.placed_at, order.cancelled_at)
        payload = {
            "ok": False,
            "code": "NOT_CANCELLABLE",
            "message": f"Order cannot be cancelled while in status {status}.",
            "details": {"order_id": str(order.id), "status": status},
        }
        await db.rollback()
        return payload

    order.cancelled_at = datetime.now(timezone.utc)
    await db.commit()
    return {
        "ok": True,
        "order_id": str(order.id),
        "status": "CANCELLED",
    }
