"""Evaluation token endpoint: creates a fresh isolated eval user and returns a JWT."""

from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import create_access_token
from app.config import get_settings
from app.db.models import User
from app.db.session import get_db
from app.domain.eta import get_city_centre
from app.errors import AppError
from app.guardrails.normalize import normalize_allergens, normalize_city, normalize_diet

router = APIRouter(prefix="/api/eval", tags=["eval"])

# Simple in-memory per-IP sliding window to protect free-tier quotas (MASTER_PLAN Section 8).
_WINDOW_SECONDS = 60.0
_ip_hits: dict[str, deque[float]] = defaultdict(deque)


def _check_rate_limit(client_ip: str) -> None:
    limit = get_settings().eval_token_rate_limit_per_min
    if limit <= 0:
        return
    now = time.monotonic()
    bucket = _ip_hits[client_ip]
    cutoff = now - _WINDOW_SECONDS
    while bucket and bucket[0] < cutoff:
        bucket.popleft()
    if len(bucket) >= limit:
        raise AppError(
            code="RATE_LIMITED",
            message="Too many eval token requests. Please retry shortly.",
            status_code=429,
        )
    bucket.append(now)


def reset_rate_limiter() -> None:
    """Clear in-memory rate-limit counters (used by tests)."""
    _ip_hits.clear()


class EvalTokenRequest(BaseModel):
    diet: str
    allergens: list[str] = Field(default_factory=list)
    city: str
    budget: int | None = Field(default=None, gt=0)


class EvalTokenResponse(BaseModel):
    token: str


@router.post("/token", response_model=EvalTokenResponse)
async def create_eval_token(
    payload: EvalTokenRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> EvalTokenResponse:
    """Create a fresh eval user with normalized safety profile and return its JWT."""
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(client_ip)

    diet = normalize_diet(payload.diet)
    allergens = normalize_allergens(payload.allergens)
    city = normalize_city(payload.city)
    lat, lng = get_city_centre(city)

    user = User(
        email=None,
        password_hash=None,
        diet=diet,
        allergens=allergens,
        city=city,
        address=None,
        lat=lat,
        lng=lng,
        default_budget=payload.budget,
        is_eval=True,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    token = create_access_token(user.id, is_eval=True)
    return EvalTokenResponse(token=token)
