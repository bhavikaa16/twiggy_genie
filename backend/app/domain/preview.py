"""Order preview and cryptographic confirmation ticket issuance."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import CartItem, Confirmation, Dish, Restaurant, User
from app.domain.cart import (
    compute_cart_hash,
    invalidate_pending_confirmations,
    lock_or_create_cart,
)
from app.domain.eta import calculate_eta_minutes
from app.guardrails.allergens import check_allergens_allowed
from app.guardrails.budget import evaluate_high_value
from app.guardrails.diet import check_diet_allowed

CONFIRMATION_TTL_MINUTES = 5


def hash_confirmation_id(raw_id: str) -> str:
    """Return SHA-256 hex digest of a raw confirmation token."""
    return hashlib.sha256(raw_id.encode("utf-8")).hexdigest()


async def preview_order(db: AsyncSession, user: User) -> dict[str, Any]:
    """Re-validate the user's cart and issue a single-use 5-minute confirmation token.

    Only the SHA-256 hash of the token is stored in Postgres. Any older unused
    confirmations for this user are invalidated immediately.
    """
    cart = await lock_or_create_cart(db, user.id)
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
            "message": "Your cart is empty. Add items before previewing an order.",
            "details": {},
        }

    restaurant = rows[0][2]
    if not restaurant.is_open:
        payload = {
            "ok": False,
            "code": "RESTAURANT_CLOSED",
            "message": f"{restaurant.name} ({restaurant.id}) is currently closed.",
            "details": {"restaurant_id": restaurant.id},
        }
        await db.rollback()
        return payload

    items: list[dict[str, Any]] = []
    total = 0
    longest_prep = 0

    for ci, dish, dish_rest in rows:
        if dish_rest.id != restaurant.id:
            await db.rollback()
            return {
                "ok": False,
                "code": "MIXED_RESTAURANT",
                "message": "Cart contains items from multiple restaurants.",
                "details": {},
            }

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

        unit_price = int(dish.price)
        qty = int(ci.quantity)
        subtotal = unit_price * qty
        total += subtotal
        longest_prep = max(longest_prep, int(dish.prep_minutes))
        items.append(
            {
                "dish_id": dish.id,
                "name": dish.name,
                "unit_price": unit_price,
                "quantity": qty,
                "subtotal": subtotal,
            }
        )

    delivery_address = user.address or f"{user.city} (city centre)"
    cart_hash = compute_cart_hash(
        restaurant.id,
        items,
        total,
        delivery_address,
        float(user.lat),
        float(user.lng),
    )
    requires_high_value, reasons = evaluate_high_value(total, user.default_budget)
    eta = calculate_eta_minutes(
        longest_prep,
        float(restaurant.lat),
        float(restaurant.lng),
        float(user.lat),
        float(user.lng),
    )

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=CONFIRMATION_TTL_MINUTES)

    # New preview invalidates older unused confirmations for this user.
    await invalidate_pending_confirmations(db, user.id)

    raw_confirmation_id = secrets.token_urlsafe(32)
    confirmation = Confirmation(
        id_hash=hash_confirmation_id(raw_confirmation_id),
        user_id=user.id,
        cart_hash=cart_hash,
        total=total,
        requires_high_value=requires_high_value,
        expires_at=expires_at,
        used_at=None,
        invalidated_at=None,
        created_at=now,
    )
    db.add(confirmation)
    await db.commit()

    return {
        "ok": True,
        "confirmation_id": raw_confirmation_id,
        "expires_at": expires_at.isoformat(),
        "restaurant": {
            "id": restaurant.id,
            "name": restaurant.name,
            "city": restaurant.city,
        },
        "items": items,
        "total": total,
        "delivery_address": delivery_address,
        "eta_minutes": eta,
        "requires_confirm_high_value": requires_high_value,
        "reasons": reasons,
    }
