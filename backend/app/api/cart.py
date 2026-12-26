"""REST cart endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_user
from app.db.models import User
from app.db.session import get_db
from app.domain.cart import add_to_cart, clear_cart, view_cart

router = APIRouter(prefix="/api/cart", tags=["cart"])


class AddCartItemRequest(BaseModel):
    dish_id: str
    quantity: int = Field(default=1, ge=0, le=50)
    mode: str = "add"
    replace_cart: bool = False
    exclude_allergens: list[str] = Field(default_factory=list)
    max_cart_total: int | None = Field(default=None, gt=0)


def _status_for_refusal(code: str | None) -> int:
    if code == "NOT_FOUND":
        return 404
    if code in {"MIXED_RESTAURANT", "RESTAURANT_CLOSED"}:
        return 409
    return 400


@router.get("")
async def get_cart(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return the authenticated user's cart."""
    return await view_cart(db, current_user)


@router.post("/items")
async def post_cart_item(
    payload: AddCartItemRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Add, update, or remove a dish in the authenticated user's cart."""
    result = await add_to_cart(
        db,
        current_user,
        dish_id=payload.dish_id,
        quantity=payload.quantity,
        mode=payload.mode,
        replace_cart=payload.replace_cart,
        exclude_allergens=payload.exclude_allergens,
        max_cart_total=payload.max_cart_total,
    )
    if result.get("ok"):
        return JSONResponse(status_code=200, content=result)
    return JSONResponse(
        status_code=_status_for_refusal(result.get("code")),
        content=result,
    )


@router.delete("")
async def delete_cart(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Clear the authenticated user's cart."""
    return await clear_cart(db, current_user)
