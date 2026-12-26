"""Bearer-token authentication middleware and ContextVar for /mcp requests."""

from __future__ import annotations

import json
import uuid
from contextvars import ContextVar, Token
from typing import Any

from sqlalchemy import select
from starlette.types import ASGIApp, Receive, Scope, Send

from app.auth.jwt import decode_access_token
from app.db.models import User
from app.db.session import get_session_factory
from app.errors import AppError

_current_user_id: ContextVar[uuid.UUID | None] = ContextVar(
    "mcp_current_user_id", default=None
)


def get_mcp_user_id() -> uuid.UUID:
    """Return the authenticated user's UUID for the active MCP request."""
    user_id = _current_user_id.get()
    if user_id is None:
        raise AppError(
            code="UNAUTHORIZED",
            message="Missing authenticated MCP user context.",
            status_code=401,
        )
    return user_id


def set_mcp_user_id(user_id: uuid.UUID) -> Token[uuid.UUID | None]:
    return _current_user_id.set(user_id)


def reset_mcp_user_id(token: Token[uuid.UUID | None]) -> None:
    _current_user_id.reset(token)


async def _send_json_error(
    send: Send, status_code: int, code: str, message: str
) -> None:
    body = json.dumps(
        {"error": {"code": code, "message": message, "details": {}}}
    ).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"www-authenticate", b"Bearer"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


def _extract_bearer_token(scope: Scope) -> str | None:
    headers: list[tuple[bytes, bytes]] = scope.get("headers") or []
    for k, v in headers:
        if k.lower() == b"authorization":
            raw = v.decode("latin-1").strip()
            parts = raw.split(" ", 1)
            if len(parts) == 2 and parts[0].lower() == "bearer":
                token = parts[1].strip()
                return token or None
    return None


class MCPBearerAuthMiddleware:
    """ASGI middleware enforcing per-user Bearer JWT authentication on /mcp."""

    def __init__(self, app: ASGIApp, protected_path: str = "/mcp") -> None:
        self.app = app
        self.protected_path = protected_path.rstrip("/") or "/"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = (scope.get("path") or "").rstrip("/") or "/"
        method = (scope.get("method") or "").upper()

        # Allow CORS preflight requests through untouched.
        if method == "OPTIONS":
            await self.app(scope, receive, send)
            return

        if path != self.protected_path and not path.startswith(self.protected_path + "/"):
            await self.app(scope, receive, send)
            return

        raw_token = _extract_bearer_token(scope)
        if not raw_token:
            await _send_json_error(
                send, 401, "UNAUTHORIZED", "Missing Bearer authorization token."
            )
            return

        try:
            payload = decode_access_token(raw_token)
            user_id = uuid.UUID(str(payload["sub"]))
        except AppError as exc:
            await _send_json_error(send, exc.status_code, exc.code, exc.message)
            return
        except ValueError:
            await _send_json_error(
                send, 401, "INVALID_TOKEN", "Invalid token subject."
            )
            return

        # Verify user exists before handing off to MCP tool handlers.
        factory = get_session_factory()
        async with factory() as session:
            found = (
                await session.execute(select(User.id).where(User.id == user_id))
            ).scalar_one_or_none()
        if found is None:
            await _send_json_error(
                send, 401, "UNAUTHORIZED", "User for this token does not exist."
            )
            return

        ctx_token = set_mcp_user_id(user_id)
        try:
            await self.app(scope, receive, send)
        finally:
            reset_mcp_user_id(ctx_token)


async def load_current_mcp_user(session: Any) -> User:
    """Reload the full User ORM row for the current authenticated MCP request."""
    user_id = get_mcp_user_id()
    user = (
        await session.execute(select(User).where(User.id == user_id))
    ).scalar_one_or_none()
    if user is None:
        raise AppError(
            code="UNAUTHORIZED",
            message="User for this token does not exist.",
            status_code=401,
        )
    return user
