"""Per-user cart CRUD with PostgreSQL row locking and deterministic safety checks."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Cart, CartItem, ChatSession, Confirmation, Dish, Restaurant, User
from app.domain.eta import calculate_eta_minutes
from app.guardrails.allergens import check_allergens_allowed, effective_allergens
from app.guardrails.budget import evaluate_high_value, exceeds_request_budget
from app.guardrails.diet import check_diet_allowed

MAX_ITEM_QUANTITY = 50


def compute_cart_hash(
    restaurant_id: str | None,
    items: list[dict[str, Any]],
    total: int,
    delivery_address: str | None,
    lat: float,
    lng: float,
) -> str:
    """Compute canonical SHA-256 cart hash per MASTER_PLAN.md Section 8."""
    canonical = {
        "restaurant_id": restaurant_id,
        "items": sorted(
            [
                {
                    "dish_id": str(item["dish_id"]),
                    "quantity": int(item["quantity"]),
                    "unit_price": int(item["unit_price"]),
                }
                for item in items
            ],
            key=lambda x: x["dish_id"],
        ),
        "total": int(total),
        "delivery_address": delivery_address,
        "lat": round(float(lat), 6),
        "lng": round(float(lng), 6),
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


async def lock_or_create_cart(db: AsyncSession, user_id: uuid.UUID) -> Cart:
    """Ensure the user's cart row exists and lock it FOR UPDATE in the current txn."""
    stmt = (
        insert(Cart)
        .values(user_id=user_id, restaurant_id=None)
        .on_conflict_do_nothing(index_elements=[Cart.user_id])
    )
    await db.execute(stmt)
    locked = (
        await db.execute(
            select(Cart).where(Cart.user_id == user_id).with_for_update()
        )
    ).scalar_one()
    return locked


async def invalidate_pending_confirmations(
    db: AsyncSession, user_id: uuid.UUID
) -> None:
    """Invalidate unused confirmations and clear pending session references on cart edit."""
    now = datetime.now(timezone.utc)
    await db.execute(
        update(Confirmation)
        .where(
            Confirmation.user_id == user_id,
            Confirmation.used_at.is_(None),
            Confirmation.invalidated_at.is_(None),
        )
        .values(invalidated_at=now)
    )
    await db.execute(
        update(ChatSession)
        .where(ChatSession.user_id == user_id)
        .values(pending_confirmation_id=None, pending_requires_high_value=None)
    )


async def _load_cart_snapshot(
    db: AsyncSession, user: User, cart: Cart
) -> dict[str, Any]:
    rows = (
        await db.execute(
            select(CartItem, Dish, Restaurant)
            .join(Dish, CartItem.dish_id == Dish.id)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(CartItem.user_id == user.id)
            .order_by(CartItem.dish_id)
            # Core INSERT..ON CONFLICT / DELETE bypasses SQLAlchemy's identity map,
            # so always refresh ORM instances from Postgres when building the snapshot.
            .execution_options(populate_existing=True)
        )
    ).all()

    if not rows:
        return {
            "ok": True,
            "items": [],
            "restaurant": None,
            "total": 0,
            "eta_minutes": None,
            "warnings": [],
        }

    items: list[dict[str, Any]] = []
    warnings: list[str] = []
    total = 0
    longest_prep = 0
    restaurant = rows[0][2]

    for ci, dish, _ in rows:
        unit_price = int(dish.price)
        qty = int(ci.quantity)
        subtotal = unit_price * qty
        total += subtotal
        longest_prep = max(longest_prep, int(dish.prep_minutes))
        items.append(
            {
                "dish_id": dish.id,
                "name": dish.name,
                "veg_type": dish.veg_type,
                "unit_price": unit_price,
                "quantity": qty,
                "subtotal": subtotal,
                "spice_level": int(dish.spice_level),
                "allergens": list(dish.allergens or []),
                "prep_minutes": int(dish.prep_minutes),
            }
        )
        diet_ok, diet_reasons = check_diet_allowed(
            user.diet, dish.veg_type, bool(dish.jain_friendly)
        )
        if not diet_ok:
            warnings.append(f"{dish.name}: {', '.join(diet_reasons)}")
        allergen_ok, _, allergen_reasons = check_allergens_allowed(
            user.allergens, dish.allergens, dish.veg_type
        )
        if not allergen_ok:
            warnings.append(f"{dish.name}: {', '.join(allergen_reasons)}")

    if not restaurant.is_open:
        warnings.append(f"{restaurant.name} is currently closed.")

    high_value, hv_reasons = evaluate_high_value(total, user.default_budget)
    if high_value:
        warnings.extend(hv_reasons)

    # MASTER_PLAN Section 9: cart ETA uses longest prep across items.
    eta = calculate_eta_minutes(
        longest_prep,
        float(restaurant.lat),
        float(restaurant.lng),
        float(user.lat),
        float(user.lng),
    )

    return {
        "ok": True,
        "items": items,
        "restaurant": {
            "id": restaurant.id,
            "name": restaurant.name,
            "city": restaurant.city,
            "cuisine": restaurant.cuisine,
            "is_open": bool(restaurant.is_open),
        },
        "total": total,
        "eta_minutes": eta,
        "warnings": warnings,
    }


async def view_cart(db: AsyncSession, user: User) -> dict[str, Any]:
    """Return the authenticated user's current cart with warnings and ETA."""
    cart = (
        await db.execute(select(Cart).where(Cart.user_id == user.id))
    ).scalar_one_or_none()
    if cart is None:
        return {
            "ok": True,
            "items": [],
            "restaurant": None,
            "total": 0,
            "eta_minutes": None,
            "warnings": [],
        }
    return await _load_cart_snapshot(db, user, cart)


async def add_to_cart(
    db: AsyncSession,
    user: User,
    *,
    dish_id: str,
    quantity: int = 1,
    mode: str = "add",
    replace_cart: bool = False,
    exclude_allergens: Iterable[str] | None = None,
    max_cart_total: int | None = None,
) -> dict[str, Any]:
    """Add, update, or remove a dish in the user's cart with full safety enforcement."""
    mode_l = (mode or "add").strip().lower()
    if mode_l not in {"add", "set"}:
        return {
            "ok": False,
            "code": "INVALID_MODE",
            "message": "mode must be 'add' or 'set'.",
            "details": {"mode": mode},
        }
    if quantity < 0 or (mode_l == "add" and quantity < 1) or quantity > MAX_ITEM_QUANTITY:
        return {
            "ok": False,
            "code": "INVALID_QUANTITY",
            "message": f"quantity must be between {'0' if mode_l == 'set' else '1'} and {MAX_ITEM_QUANTITY}.",
            "details": {"quantity": quantity, "mode": mode_l},
        }

    did = dish_id.strip()
    row = (
        await db.execute(
            select(Dish, Restaurant)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Dish.id == did)
        )
    ).first()
    if row is None:
        return {
            "ok": False,
            "code": "NOT_FOUND",
            "message": f"Dish {did!r} was not found.",
            "details": {"dish_id": did},
        }
    dish, restaurant = row

    cart = await lock_or_create_cart(db, user.id)

    # Allow removing an item cleanly even if restaurant later closed or allergens changed.
    if mode_l == "set" and quantity == 0:
        await db.execute(
            delete(CartItem).where(
                CartItem.user_id == user.id, CartItem.dish_id == dish.id
            )
        )
        remaining = (
            await db.execute(
                select(CartItem.dish_id).where(CartItem.user_id == user.id)
            )
        ).first()
        if remaining is None:
            cart.restaurant_id = None
        cart.updated_at = datetime.now(timezone.utc)
        await invalidate_pending_confirmations(db, user.id)
        await db.commit()
        return await _load_cart_snapshot(db, user, cart)

    # Closed restaurant check.
    if not restaurant.is_open:
        payload = {
            "ok": False,
            "code": "RESTAURANT_CLOSED",
            "message": f"{restaurant.name} ({restaurant.id}) is currently closed and cannot accept orders.",
            "details": {"restaurant_id": restaurant.id, "dish_id": dish.id},
        }
        await db.rollback()
        return payload

    # Diet check.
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

    # Allergen check (profile union request-level exclusions).
    blocked_allergens = effective_allergens(user.allergens, exclude_allergens)
    allergen_ok, matched, allergen_reasons = check_allergens_allowed(
        blocked_allergens, dish.allergens, dish.veg_type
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

    # Existing cart items.
    existing_items = (
        await db.execute(
            select(CartItem, Dish)
            .join(Dish, CartItem.dish_id == Dish.id)
            .where(CartItem.user_id == user.id)
        )
    ).all()

    if (
        cart.restaurant_id is not None
        and cart.restaurant_id != restaurant.id
        and existing_items
    ):
        if not replace_cart:
            payload = {
                "ok": False,
                "code": "MIXED_RESTAURANT",
                "message": "Your cart contains items from another restaurant. Pass replace_cart=true or clear the cart first.",
                "details": {
                    "current_restaurant_id": cart.restaurant_id,
                    "requested_restaurant_id": restaurant.id,
                },
            }
            await db.rollback()
            return payload
        await db.execute(delete(CartItem).where(CartItem.user_id == user.id))
        existing_items = []
        cart.restaurant_id = restaurant.id

    # Compute projected quantities and total before persisting.
    qty_map: dict[str, tuple[int, int]] = {
        ci.dish_id: (int(ci.quantity), int(d.price)) for ci, d in existing_items
    }
    current_qty = qty_map.get(dish.id, (0, int(dish.price)))[0]
    new_qty = quantity if mode_l == "set" else current_qty + quantity
    if new_qty > MAX_ITEM_QUANTITY:
        payload = {
            "ok": False,
            "code": "INVALID_QUANTITY",
            "message": f"Quantity for {dish.name} cannot exceed {MAX_ITEM_QUANTITY}.",
            "details": {"dish_id": dish.id, "resulting_quantity": new_qty},
        }
        await db.rollback()
        return payload
    qty_map[dish.id] = (new_qty, int(dish.price))
    projected_total = sum(q * p for q, p in qty_map.values())

    if exceeds_request_budget(projected_total, max_cart_total):
        payload = {
            "ok": False,
            "code": "OVER_REQUEST_BUDGET",
            "message": f"Adding {dish.name} brings cart total to ₹{projected_total}, exceeding the ₹{max_cart_total} cap.",
            "details": {
                "projected_total": projected_total,
                "max_cart_total": max_cart_total,
            },
        }
        await db.rollback()
        return payload

    cart.restaurant_id = restaurant.id
    cart.updated_at = datetime.now(timezone.utc)

    upsert = (
        insert(CartItem)
        .values(user_id=user.id, dish_id=dish.id, quantity=new_qty)
        .on_conflict_do_update(
            index_elements=[CartItem.user_id, CartItem.dish_id],
            set_={"quantity": new_qty},
        )
    )
    await db.execute(upsert)
    await invalidate_pending_confirmations(db, user.id)
    await db.commit()

    return await _load_cart_snapshot(db, user, cart)


async def clear_cart(db: AsyncSession, user: User) -> dict[str, Any]:
    """Clear all items from the user's cart and invalidate pending confirmations."""
    cart = await lock_or_create_cart(db, user.id)
    await db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    cart.restaurant_id = None
    cart.updated_at = datetime.now(timezone.utc)
    await invalidate_pending_confirmations(db, user.id)
    await db.commit()
    return {
        "ok": True,
        "items": [],
        "restaurant": None,
        "total": 0,
        "eta_minutes": None,
        "warnings": [],
    }
