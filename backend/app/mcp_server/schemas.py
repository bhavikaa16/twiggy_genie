"""Pydantic helper schemas for MCP tool responses and validation."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ToolRefusal(BaseModel):
    ok: Literal[False] = False
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class SearchRestaurantsInput(BaseModel):
    query: str | None = None
    cuisine: str | None = None
    category: str | None = None
    veg_only: bool = False
    jain_only: bool = False
    max_price: int | None = None
    min_rating: float | None = None
    max_eta_minutes: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None
    exclude_allergens: list[str] = Field(default_factory=list)
    limit: int = 5


class GetMenuInput(BaseModel):
    restaurant_id: str
    exclude_allergens: list[str] = Field(default_factory=list)


class AddToCartInput(BaseModel):
    dish_id: str
    quantity: int = 1
    mode: Literal["add", "set"] = "add"
    replace_cart: bool = False
    exclude_allergens: list[str] = Field(default_factory=list)
    max_cart_total: int | None = None


class PlaceOrderInput(BaseModel):
    confirmation_id: str
    confirm_high_value: bool = False


class OrderIdInput(BaseModel):
    order_id: str
