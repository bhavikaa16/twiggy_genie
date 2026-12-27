"""Code-enforced order approval flow — the ONLY module allowed to call `place_order`."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.mcp_client import MCPToolClient
from app.db.models import ChatSession

_PUNCT_STRIP_RE = re.compile(r"^[.!?,;:\s]+|[.!?,;:\s]+$")

# Strict whole-message approval phrases (English + Hinglish).
# Any compound/edit message like "yes but make it two" MUST NOT match.
_APPROVAL_PHRASES: frozenset[str] = frozenset(
    {
        "yes",
        "y",
        "yep",
        "yeah",
        "confirm",
        "confirmed",
        "ok",
        "okay",
        "sure",
        "haan",
        "han",
        "ha",
        "haa",
        "pakka",
        "go ahead",
        "do it",
        "place it",
        "place order",
        "place the order",
        "confirm order",
        "confirm it",
        "yes confirm",
        "yes please",
        "yes order",
        "order kar do",
        "order kardo",
        "order kr do",
        "haan kar do",
        "haan order kar do",
        "haa kar do",
        "confirm kar do",
    }
)


def is_whole_message_approval(message: str) -> bool:
    """Return True only when the entire message is an unambiguous approval phrase.

    Compound phrases such as ``"yes but make it two"`` return False so the agent
    treats them as an edit instead of placing an order.
    """
    cleaned = _PUNCT_STRIP_RE.sub("", (message or "").strip().lower())
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned in _APPROVAL_PHRASES


async def clear_pending_confirmation(
    db: AsyncSession,
    chat_session: ChatSession,
) -> None:
    """Clear any pending confirmation state on a chat session."""
    if (
        chat_session.pending_confirmation_id is None
        and chat_session.pending_requires_high_value is None
    ):
        return
    chat_session.pending_confirmation_id = None
    chat_session.pending_requires_high_value = None
    db.add(chat_session)
    await db.commit()


async def execute_pending_approval(
    db: AsyncSession,
    chat_session: ChatSession,
    mcp_client: MCPToolClient,
    *,
    high_value_confirmed: bool = False,
) -> dict[str, Any]:
    """Invoke MCP ``place_order`` using the session's stored confirmation_id.

    This is the ONLY code path in the agent layer that calls ``place_order``.
    For high-value/over-budget previews, a second explicit confirmation
    (``high_value_confirmed=True``) is required; otherwise the confirmation stays
    pending on the session.
    """
    conf_id = chat_session.pending_confirmation_id
    if not conf_id:
        return {
            "ok": False,
            "code": "NO_PENDING_CONFIRMATION",
            "message": "There is no pending order preview to confirm. Please preview your cart first.",
            "details": {},
        }

    requires_hv = bool(chat_session.pending_requires_high_value)
    if requires_hv and not high_value_confirmed:
        return {
            "ok": False,
            "code": "HIGH_VALUE_NOT_CONFIRMED",
            "message": "This order exceeds ₹2,000 or your default budget. Please explicitly confirm the high-value order to proceed.",
            "details": {"requires_confirm_high_value": True},
        }

    result = await mcp_client.call_tool(
        "place_order",
        {
            "confirmation_id": conf_id,
            "confirm_high_value": bool(high_value_confirmed),
        },
    )

    if result.get("ok"):
        await clear_pending_confirmation(db, chat_session)
    elif result.get("code") in {
        "CONFIRMATION_INVALID",
        "CONFIRMATION_EXPIRED",
        "CONFIRMATION_USED",
        "CART_CHANGED",
        "EMPTY_CART",
    }:
        await clear_pending_confirmation(db, chat_session)

    return result
