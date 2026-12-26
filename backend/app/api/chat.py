"""SSE chat and confirmation endpoints."""

from __future__ import annotations

import json
import time
import uuid
from collections import defaultdict, deque
from collections.abc import AsyncIterator, Callable
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.llm.base import LLMAdapter
from app.agent.llm.gemini import GeminiLLMAdapter
from app.agent.loop import run_chat_turn, run_confirm_turn
from app.agent.mcp_client import MCPToolClient
from app.auth.deps import get_current_user
from app.config import get_settings
from app.db.models import User
from app.db.session import get_db
from app.errors import AppError

router = APIRouter(prefix="/api/chat", tags=["chat"])

# Optional overrides for pytest (zero-quota FakeLLMAdapter + ASGI MCP transport).
_llm_override: Callable[[], LLMAdapter] | None = None
_mcp_factory_override: Callable[[str], MCPToolClient] | None = None

# Simple per-user rate limit protecting free LLM quotas (MASTER_PLAN Section 8).
_CHAT_RATE_WINDOW_SEC = 60.0
_CHAT_RATE_LIMIT = 30
_user_hits: dict[uuid.UUID, deque[float]] = defaultdict(deque)


def set_chat_overrides(
    *,
    llm_factory: Callable[[], LLMAdapter] | None = None,
    mcp_factory: Callable[[str], MCPToolClient] | None = None,
) -> None:
    global _llm_override, _mcp_factory_override
    _llm_override = llm_factory
    _mcp_factory_override = mcp_factory


def reset_chat_rate_limiter() -> None:
    _user_hits.clear()


def _check_user_rate_limit(user_id: uuid.UUID) -> None:
    now = time.monotonic()
    bucket = _user_hits[user_id]
    cutoff = now - _CHAT_RATE_WINDOW_SEC
    while bucket and bucket[0] < cutoff:
        bucket.popleft()
    if len(bucket) >= _CHAT_RATE_LIMIT:
        raise AppError(
            code="RATE_LIMITED",
            message="Too many chat requests. Please wait a moment.",
            status_code=429,
        )
    bucket.append(now)


def _extract_bearer(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    parts = auth.split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
        return parts[1].strip()
    raise AppError(
        code="UNAUTHORIZED",
        message="Missing Bearer authorization token.",
        status_code=401,
    )


def _build_llm() -> LLMAdapter:
    if _llm_override is not None:
        return _llm_override()
    settings = get_settings()
    if settings.llm_provider.lower() == "gemini":
        return GeminiLLMAdapter()
    raise AppError(
        code="LLM_NOT_CONFIGURED",
        message=f"Unsupported LLM_PROVIDER: {settings.llm_provider!r}",
        status_code=500,
    )


def _build_mcp_client(bearer_token: str, request: Request) -> MCPToolClient:
    if _mcp_factory_override is not None:
        return _mcp_factory_override(bearer_token)
    base_url = str(request.base_url).rstrip("/")
    return MCPToolClient(bearer_token, base_url=base_url)


def _format_sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


class ChatRequest(BaseModel):
    session_id: uuid.UUID | None = None
    message: str


class ChatConfirmRequest(BaseModel):
    session_id: uuid.UUID
    high_value: bool = False


@router.post("")
async def post_chat(
    payload: ChatRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """Stream Genie agent turn events over SSE."""
    _check_user_rate_limit(current_user.id)
    token = _extract_bearer(request)
    llm = _build_llm()
    mcp_client = _build_mcp_client(token, request)

    async def event_stream() -> AsyncIterator[str]:
        async for event_name, data in run_chat_turn(
            db=db,
            user=current_user,
            message=payload.message,
            session_id=payload.session_id,
            llm=llm,
            mcp_client=mcp_client,
        ):
            yield _format_sse(event_name, data)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/confirm")
async def post_chat_confirm(
    payload: ChatConfirmRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """Confirm a pending order preview via SSE (button click path)."""
    token = _extract_bearer(request)
    mcp_client = _build_mcp_client(token, request)

    async def event_stream() -> AsyncIterator[str]:
        async for event_name, data in run_confirm_turn(
            db=db,
            user=current_user,
            session_id=payload.session_id,
            high_value=payload.high_value,
            mcp_client=mcp_client,
        ):
            yield _format_sse(event_name, data)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
