"""REST order endpoints: preview, place, list, get, cancel, and SSE status events."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_user
from app.db.models import User
from app.db.session import get_db
from app.domain.orders import (
    cancel_order,
    get_order,
    list_orders,
    place_order,
    track_order,
)
from app.domain.preview import preview_order
from app.errors import AppError

router = APIRouter(prefix="/api/orders", tags=["orders"])


class PlaceOrderRequest(BaseModel):
    confirmation_id: str
    confirm_high_value: bool = False


def _status_for_refusal(code: str | None) -> int:
    if code == "NOT_FOUND":
        return 404
    if code in {
        "CONFIRMATION_USED",
        "CART_CHANGED",
        "RESTAURANT_CLOSED",
        "NOT_CANCELLABLE",
        "HIGH_VALUE_NOT_CONFIRMED",
    }:
        return 409
    return 400


@router.post("/preview")
async def post_preview_order(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Preview the current cart and issue a 5-minute single-use confirmation_id."""
    result = await preview_order(db, current_user)
    if result.get("ok"):
        return JSONResponse(status_code=200, content=result)
    return JSONResponse(
        status_code=_status_for_refusal(result.get("code")),
        content=result,
    )


@router.post("")
async def post_place_order(
    payload: PlaceOrderRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Place an order atomically using a valid confirmation_id."""
    result = await place_order(
        db,
        current_user,
        confirmation_id=payload.confirmation_id,
        confirm_high_value=payload.confirm_high_value,
    )
    if result.get("ok"):
        return JSONResponse(status_code=200, content=result)
    return JSONResponse(
        status_code=_status_for_refusal(result.get("code")),
        content=result,
    )


@router.get("")
async def get_my_orders(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List only the authenticated user's orders."""
    orders = await list_orders(db, current_user)
    return {"ok": True, "orders": orders}


@router.get("/{order_id}")
async def get_my_order(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Get a single order belonging to the authenticated user (404 otherwise)."""
    order = await get_order(db, current_user, order_id)
    if order is None:
        raise AppError(
            code="NOT_FOUND",
            message="Order not found.",
            status_code=404,
            details={"order_id": order_id},
        )
    return {"ok": True, "order": order}


@router.post("/{order_id}/cancel")
async def post_cancel_order(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Cancel an order belonging to the authenticated user while PLACED or ACCEPTED."""
    result = await cancel_order(db, current_user, order_id)
    if result.get("ok"):
        return JSONResponse(status_code=200, content=result)
    return JSONResponse(
        status_code=_status_for_refusal(result.get("code")),
        content=result,
    )


@router.get("/{order_id}/events")
async def stream_order_events(
    order_id: str,
    request: Request,
    max_events: int = Query(default=60, ge=1, le=300),
    poll_seconds: float = Query(default=1.0, ge=0.05, le=10.0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """Stream SSE `status` events for an owned order (404 if missing or foreign)."""
    initial = await track_order(db, current_user, order_id)
    if not initial.get("ok"):
        raise AppError(
            code="NOT_FOUND",
            message="Order not found.",
            status_code=404,
            details={"order_id": order_id},
        )

    async def event_generator() -> AsyncIterator[str]:
        last_status: str | None = None
        sent = 0
        state = initial

        while sent < max_events:
            if await request.is_disconnected():
                break

            status = str(state["status"])
            if status != last_status:
                payload = json.dumps(state, separators=(",", ":"))
                yield f"event: status\ndata: {payload}\n\n"
                last_status = status
                sent += 1

            if status in {"DELIVERED", "CANCELLED"}:
                break

            await asyncio.sleep(poll_seconds)
            next_state = await track_order(db, current_user, order_id)
            if not next_state.get("ok"):
                break
            state = next_state

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
