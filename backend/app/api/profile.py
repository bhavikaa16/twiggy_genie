"""User profile GET/PUT endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_user
from app.db.models import User
from app.db.session import get_db
from app.domain.eta import get_city_centre
from app.guardrails.normalize import normalize_allergens, normalize_city, normalize_diet

router = APIRouter(prefix="/api/profile", tags=["profile"])


class ProfileResponse(BaseModel):
    id: uuid.UUID
    email: str | None
    diet: str
    allergens: list[str]
    city: str
    address: str | None
    lat: float
    lng: float
    default_budget: int | None
    is_eval: bool
    created_at: datetime


class ProfileUpdateRequest(BaseModel):
    address: str | None = None
    diet: str | None = None
    allergens: list[str] | None = None
    default_budget: int | None = Field(default=None, gt=0)
    city: str | None = None


def user_to_profile(user: User) -> ProfileResponse:
    return ProfileResponse(
        id=user.id,
        email=user.email,
        diet=user.diet,
        allergens=list(user.allergens or []),
        city=user.city,
        address=user.address,
        lat=float(user.lat),
        lng=float(user.lng),
        default_budget=user.default_budget,
        is_eval=bool(user.is_eval),
        created_at=user.created_at,
    )


@router.get("", response_model=ProfileResponse)
async def get_profile(
    current_user: User = Depends(get_current_user),
) -> ProfileResponse:
    """Return the authenticated user's profile."""
    return user_to_profile(current_user)


@router.put("", response_model=ProfileResponse)
async def update_profile(
    payload: ProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProfileResponse:
    """Update mutable profile fields with deterministic validation and normalization."""
    fields_set = payload.model_fields_set

    if "address" in fields_set:
        current_user.address = payload.address
    if "diet" in fields_set and payload.diet is not None:
        current_user.diet = normalize_diet(payload.diet)
    if "allergens" in fields_set and payload.allergens is not None:
        current_user.allergens = normalize_allergens(payload.allergens)
    if "default_budget" in fields_set:
        current_user.default_budget = payload.default_budget
    if "city" in fields_set and payload.city is not None:
        city = normalize_city(payload.city)
        lat, lng = get_city_centre(city)
        current_user.city = city
        current_user.lat = lat
        current_user.lng = lng

    db.add(current_user)
    await db.commit()
    await db.refresh(current_user)
    return user_to_profile(current_user)
