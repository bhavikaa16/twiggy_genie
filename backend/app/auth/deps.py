"""FastAPI authentication dependencies."""

from __future__ import annotations

import uuid

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import decode_access_token
from app.db.models import User
from app.db.session import get_db
from app.errors import AppError

_bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Resolve the authenticated user strictly from the Bearer JWT."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AppError(
            code="UNAUTHORIZED",
            message="Missing Bearer authorization token.",
            status_code=401,
        )

    payload = decode_access_token(credentials.credentials)
    user_id = uuid.UUID(str(payload["sub"]))

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise AppError(
            code="UNAUTHORIZED",
            message="User associated with this token no longer exists.",
            status_code=401,
        )
    return user
