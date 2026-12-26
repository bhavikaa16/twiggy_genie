"""JWT creation and verification using PyJWT."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt

from app.config import get_settings
from app.errors import AppError


def create_access_token(
    user_id: uuid.UUID | str,
    *,
    is_eval: bool = False,
    expires_days: int | None = None,
) -> str:
    """Create a signed Bearer JWT with a 7-day default lifetime."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    ttl_days = settings.jwt_expire_days if expires_days is None else expires_days
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "typ": "access",
        "is_eval": bool(is_eval),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(days=ttl_days)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    """Validate and decode a Bearer JWT; raise AppError(401) on any failure."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "exp", "iat"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AppError(
            code="TOKEN_EXPIRED",
            message="Authentication token has expired.",
            status_code=401,
        ) from exc
    except jwt.PyJWTError as exc:
        raise AppError(
            code="INVALID_TOKEN",
            message="Invalid authentication token.",
            status_code=401,
        ) from exc

    if payload.get("typ") != "access":
        raise AppError(
            code="INVALID_TOKEN",
            message="Invalid token type.",
            status_code=401,
        )

    try:
        uuid.UUID(str(payload["sub"]))
    except ValueError as exc:
        raise AppError(
            code="INVALID_TOKEN",
            message="Invalid token subject.",
            status_code=401,
        ) from exc

    return payload
