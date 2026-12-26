"""REST catalog endpoints: restaurant search and menu."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_user
from app.db.models import User
from app.db.session import get_db
from app.domain.search import get_menu, search_restaurants

router = APIRouter(prefix="/api/restaurants", tags=["catalog"])


def _split_allergens(values: list[str] | None) -> list[str]:
    if not values:
        return []
    out: list[str] = []
    for v in values:
        for part in v.split(","):
            s = part.strip()
            if s:
                out.append(s)
    return out


@router.get("")
async def list_restaurants(
    query: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    category: str | None = Query(default=None),
    veg_only: bool = Query(default=False),
    jain_only: bool = Query(default=False),
    max_price: int | None = Query(default=None, ge=0),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    max_eta_minutes: int | None = Query(default=None, ge=0),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    exclude_allergens: list[str] | None = Query(default=None),
    limit: int = Query(default=5, ge=1, le=20),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Search restaurants in the user's city using the same filters as MCP."""
    return await search_restaurants(
        db,
        current_user,
        query=query,
        cuisine=cuisine,
        category=category,
        veg_only=veg_only,
        jain_only=jain_only,
        max_price=max_price,
        min_rating=min_rating,
        max_eta_minutes=max_eta_minutes,
        min_spice=min_spice,
        max_spice=max_spice,
        exclude_allergens=_split_allergens(exclude_allergens),
        limit=limit,
    )


@router.get("/{restaurant_id}/menu")
async def get_restaurant_menu(
    restaurant_id: str,
    exclude_allergens: list[str] | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Return a restaurant's menu annotated with allowed and block_reasons."""
    result = await get_menu(
        db,
        current_user,
        restaurant_id,
        exclude_allergens=_split_allergens(exclude_allergens),
    )
    status_code = 200 if result.get("ok") else 404
    return JSONResponse(status_code=status_code, content=result)
