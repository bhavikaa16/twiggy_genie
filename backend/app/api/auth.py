"""Authentication endpoints: signup and login."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.profile import ProfileResponse, user_to_profile
from app.auth.jwt import create_access_token
from app.auth.passwords import hash_password, verify_password
from app.db.models import User
from app.db.session import get_db
from app.domain.eta import get_city_centre
from app.errors import AppError
from app.guardrails.normalize import normalize_allergens, normalize_city, normalize_diet

router = APIRouter(prefix="/api/auth", tags=["auth"])


class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    diet: str = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    address: str | None = None
    default_budget: int | None = Field(default=None, gt=0)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)


class AuthResponse(BaseModel):
    token: str
    user: ProfileResponse


@router.post("/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def signup(
    payload: SignupRequest,
    db: AsyncSession = Depends(get_db),
) -> AuthResponse:
    """Register a new user account and return a Bearer JWT."""
    email = payload.email.strip().lower()
    diet = normalize_diet(payload.diet)
    allergens = normalize_allergens(payload.allergens)
    city = normalize_city(payload.city)
    lat, lng = get_city_centre(city)

    existing = await db.execute(select(User.id).where(User.email == email))
    if existing.scalar_one_or_none() is not None:
        raise AppError(
            code="EMAIL_EXISTS",
            message="An account with this email already exists.",
            status_code=409,
        )

    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        diet=diet,
        allergens=allergens,
        city=city,
        address=payload.address,
        lat=lat,
        lng=lng,
        default_budget=payload.default_budget,
        is_eval=False,
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise AppError(
            code="EMAIL_EXISTS",
            message="An account with this email already exists.",
            status_code=409,
        ) from exc
    await db.refresh(user)

    token = create_access_token(user.id, is_eval=False)
    return AuthResponse(token=token, user=user_to_profile(user))


@router.post("/login", response_model=AuthResponse)
async def login(
    payload: LoginRequest,
    db: AsyncSession = Depends(get_db),
) -> AuthResponse:
    """Authenticate an existing user and return a Bearer JWT."""
    email = payload.email.strip().lower()
    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()

    if user is None or not verify_password(payload.password, user.password_hash):
        raise AppError(
            code="INVALID_CREDENTIALS",
            message="Invalid email or password.",
            status_code=401,
        )

    token = create_access_token(user.id, is_eval=user.is_eval)
    return AuthResponse(token=token, user=user_to_profile(user))
