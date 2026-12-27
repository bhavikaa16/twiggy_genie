"""Genie custom tool-calling agent loop over /mcp with SSE event streaming."""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.approval import (
    clear_pending_confirmation,
    execute_pending_approval,
    is_whole_message_approval,
)
from app.agent.constraints import (
    extract_constraints,
    inject_constraints_into_tool_args,
    merge_constraints,
)
from app.agent.llm.base import (
    LLMAdapter,
    QuotaExhaustedError,
    ToolDeclaration,
)
from app.agent.mcp_client import MCPToolClient
from app.agent.prompts import build_system_prompt
from app.db.models import ChatMessage, ChatSession, User
from app.domain.preferences import get_most_frequent_order

MAX_MODEL_CALLS_PER_TURN = 8

# Hard security rule: the LLM NEVER receives place_order.
_FORBIDDEN_LLM_TOOLS: frozenset[str] = frozenset({"place_order"})

_CLARIFICATION_TOOL = ToolDeclaration(
    name="ask_clarification",
    description=(
        "Ask the user ONE concise clarifying question and end the turn. "
        "Use ONLY when acting would be a guess (e.g., no food signal or ambiguous edit target)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "question": {
                "type": "string",
                "description": "One concise clarifying question for the user.",
            }
        },
        "required": ["question"],
    },
)


def _strip_secrets(tool_name: str, result: dict[str, Any]) -> dict[str, Any]:
    """Never expose raw ``confirmation_id`` to the LLM context."""
    cleaned = dict(result)
    if tool_name == "preview_order" and "confirmation_id" in cleaned:
        cleaned.pop("confirmation_id", None)
        cleaned["confirmation_pending"] = bool(cleaned.get("ok"))
    return cleaned


def _summarize_result(tool_name: str, result: dict[str, Any]) -> str:
    if not result.get("ok"):
        return f"Refused ({result.get('code')}): {result.get('message', '')}"
    if tool_name == "search_restaurants":
        count = len(result.get("restaurants") or [])
        return f"Found {count} safe restaurant(s)."
    if tool_name == "get_menu":
        dishes = result.get("dishes") or []
        allowed = sum(1 for d in dishes if d.get("allowed"))
        return f"Loaded {len(dishes)} dish(es) ({allowed} allowed)."
    if tool_name in {"add_to_cart", "view_cart"}:
        return f"Cart: {len(result.get('items') or [])} item(s), total ₹{result.get('total', 0)}."
    if tool_name == "preview_order":
        return f"Preview ready: total ₹{result.get('total', 0)}, high_value={result.get('requires_confirm_high_value')}."
    if tool_name == "place_order":
        return f"Order placed ({result.get('order_id')})."
    if tool_name == "track_order":
        return f"Status: {result.get('status')}."
    if tool_name == "cancel_order":
        return f"Order cancelled ({result.get('status')})."
    return "OK"


async def _load_or_create_session(
    db: AsyncSession,
    user: User,
    session_id: uuid.UUID | None,
) -> ChatSession:
    if session_id is not None:
        existing = (
            await db.execute(
                select(ChatSession).where(
                    ChatSession.id == session_id,
                    ChatSession.user_id == user.id,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing
    session = ChatSession(
        user_id=user.id,
        constraints={},
        pending_confirmation_id=None,
        pending_requires_high_value=None,
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session


async def _load_history(
    db: AsyncSession, session_id: uuid.UUID
) -> list[dict[str, Any]]:
    rows = (
        (
            await db.execute(
                select(ChatMessage)
                .where(ChatMessage.session_id == session_id)
                .order_by(ChatMessage.id.asc())
            )
        )
        .scalars()
        .all()
    )
    return [{"role": r.role, "parts": r.parts} for r in rows]


async def _save_message(
    db: AsyncSession,
    session_id: uuid.UUID,
    role: str,
    parts: list[dict[str, Any]],
) -> None:
    db.add(ChatMessage(session_id=session_id, role=role, parts=parts))
    await db.commit()


def _profile_dict(user: User) -> dict[str, Any]:
    return {
        "diet": user.diet,
        "allergens": list(user.allergens or []),
        "city": user.city,
        "address": user.address,
        "default_budget": user.default_budget,
    }


def _confirm_card_payload(
    session_id: uuid.UUID,
    preview_result: dict[str, Any],
    *,
    high_value_prompt: bool = False,
) -> dict[str, Any]:
    """UI confirmation payload — omits raw confirmation_id (kept server-side)."""
    return {
        "session_id": str(session_id),
        "restaurant": preview_result.get("restaurant"),
        "items": preview_result.get("items", []),
        "total": preview_result.get("total", 0),
        "delivery_address": preview_result.get("delivery_address"),
        "eta_minutes": preview_result.get("eta_minutes"),
        "expires_at": preview_result.get("expires_at"),
        "requires_confirm_high_value": bool(
            preview_result.get("requires_confirm_high_value") or high_value_prompt
        ),
        "reasons": preview_result.get("reasons", []),
    }


async def run_chat_turn(
    *,
    db: AsyncSession,
    user: User,
    message: str,
    session_id: uuid.UUID | None,
    llm: LLMAdapter,
    mcp_client: MCPToolClient,
) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """Execute one user chat turn and yield ``(event_name, data_dict)`` SSE tuples."""
    chat_session = await _load_or_create_session(db, user, session_id)
    yield ("session", {"session_id": str(chat_session.id)})

    user_text = (message or "").strip()
    if not user_text:
        yield ("error", {"code": "EMPTY_MESSAGE", "message": "Message must not be empty."})
        yield ("done", {"session_id": str(chat_session.id)})
        return

    # Text approval is ONLY valid on the turn immediately following a preview.
    if chat_session.pending_confirmation_id:
        if is_whole_message_approval(user_text):
            await _save_message(db, chat_session.id, "user", [{"text": user_text}])
            t0 = time.monotonic()
            result = await execute_pending_approval(
                db, chat_session, mcp_client, high_value_confirmed=False
            )
            duration_ms = int((time.monotonic() - t0) * 1000)

            if result.get("code") == "HIGH_VALUE_NOT_CONFIRMED":
                yield (
                    "confirm_required",
                    {
                        "session_id": str(chat_session.id),
                        "requires_confirm_high_value": True,
                        "reasons": [result["message"]],
                    },
                )
                reply = result["message"]
                yield ("token", {"text": reply})
                await _save_message(db, chat_session.id, "model", [{"text": reply}])
                yield ("done", {"session_id": str(chat_session.id)})
                return

            yield (
                "tool_call",
                {"name": "place_order", "args": {"source": "approval_gate"}},
            )
            yield (
                "tool_result",
                {
                    "name": "place_order",
                    "ok": bool(result.get("ok")),
                    "summary": _summarize_result("place_order", result),
                    "duration_ms": duration_ms,
                    "result": result,
                },
            )
            if result.get("ok"):
                yield ("order", result)
                reply = (
                    f"Order confirmed! Order ID: {result['order_id']}. "
                    f"Estimated delivery: {result['eta_minutes']} mins."
                )
            else:
                yield ("error", result)
                reply = result.get("message", "Could not place the order.")

            yield ("token", {"text": reply})
            await _save_message(db, chat_session.id, "model", [{"text": reply}])
            yield ("done", {"session_id": str(chat_session.id)})
            return

        # Any non-approval message invalidates the pending text-consent window
        # so a later "yes" to an unrelated question cannot trigger place_order.
        await clear_pending_confirmation(db, chat_session)

    # Normal turn: extract tighten-only constraints and persist them on the session.
    extracted = extract_constraints(user_text)
    if extracted:
        chat_session.constraints = merge_constraints(chat_session.constraints, extracted)
        db.add(chat_session)
        await db.commit()
        await db.refresh(chat_session)

    history = await _load_history(db, chat_session.id)
    user_parts = [{"text": user_text}]
    history.append({"role": "user", "parts": user_parts})
    await _save_message(db, chat_session.id, "user", user_parts)

    usual_order = await get_most_frequent_order(db, user.id)
    system_prompt = build_system_prompt(
        profile=_profile_dict(user),
        constraints=dict(chat_session.constraints or {}),
        usual_order=usual_order,
    )

    try:
        mcp_tools = await mcp_client.list_tools(exclude=set(_FORBIDDEN_LLM_TOOLS))
    except Exception as exc:
        yield ("error", {"code": "MCP_UNAVAILABLE", "message": str(exc)})
        yield ("done", {"session_id": str(chat_session.id)})
        return

    tools = [*mcp_tools, _CLARIFICATION_TOOL]

    for _step in range(MAX_MODEL_CALLS_PER_TURN):
        try:
            response = await llm.generate(
                system_instruction=system_prompt,
                messages=history,
                tools=tools,
            )
        except QuotaExhaustedError as exc:
            yield ("error", {"code": "QUOTA_EXHAUSTED", "message": str(exc)})
            yield ("done", {"session_id": str(chat_session.id)})
            return
        except Exception as exc:
            yield ("error", {"code": "LLM_ERROR", "message": f"{type(exc).__name__}: {exc}"})
            yield ("done", {"session_id": str(chat_session.id)})
            return

        # Save model turn unmodified (preserves thought signatures).
        model_parts = response.raw_parts or ([{"text": response.text}] if response.text else [])
        if model_parts:
            history.append({"role": "model", "parts": model_parts})
            await _save_message(db, chat_session.id, "model", model_parts)

        if not response.tool_calls:
            if response.text:
                yield ("token", {"text": response.text})
            yield ("done", {"session_id": str(chat_session.id)})
            return

        # Check local ask_clarification first — ends the turn immediately.
        clarify_call = next(
            (tc for tc in response.tool_calls if tc.name == "ask_clarification"), None
        )
        if clarify_call is not None:
            question = str(clarify_call.args.get("question") or "Could you clarify what you'd like to order?")
            yield (
                "tool_call",
                {"name": "ask_clarification", "args": {"question": question}},
            )
            yield (
                "tool_result",
                {
                    "name": "ask_clarification",
                    "ok": True,
                    "summary": "Asked clarifying question.",
                    "duration_ms": 0,
                },
            )
            yield ("token", {"text": question})
            yield ("done", {"session_id": str(chat_session.id)})
            return

        # Execute each tool call via /mcp with deterministic constraint injection.
        fr_parts: list[dict[str, Any]] = []
        for tc in response.tool_calls:
            if tc.name in _FORBIDDEN_LLM_TOOLS:
                safe_result: dict[str, Any] = {
                    "ok": False,
                    "code": "TOOL_FORBIDDEN",
                    "message": "place_order cannot be called directly by the model.",
                    "details": {},
                }
                fr_parts.append(
                    {
                        "function_response": {
                            "id": tc.id,
                            "name": tc.name,
                            "response": safe_result,
                        }
                    }
                )
                continue

            injected_args = inject_constraints_into_tool_args(
                tc.name,
                tc.args,
                chat_session.constraints,
                profile_diet=user.diet,
            )
            yield ("tool_call", {"name": tc.name, "args": injected_args})

            t0 = time.monotonic()
            raw_result = await mcp_client.call_tool(tc.name, injected_args)
            duration_ms = int((time.monotonic() - t0) * 1000)

            # Side effects on session & SSE events before stripping confirmation_id.
            if tc.name == "add_to_cart" and raw_result.get("ok"):
                chat_session.pending_confirmation_id = None
                chat_session.pending_requires_high_value = None
                db.add(chat_session)
                await db.commit()
                yield ("cart", raw_result)
            elif tc.name == "view_cart" and raw_result.get("ok"):
                yield ("cart", raw_result)
            elif tc.name == "preview_order" and raw_result.get("ok"):
                conf_id = raw_result.get("confirmation_id")
                requires_hv = bool(raw_result.get("requires_confirm_high_value"))
                chat_session.pending_confirmation_id = str(conf_id) if conf_id else None
                chat_session.pending_requires_high_value = requires_hv
                db.add(chat_session)
                await db.commit()
                yield ("confirm_required", _confirm_card_payload(chat_session.id, raw_result))

            llm_visible_result = _strip_secrets(tc.name, raw_result)
            yield (
                "tool_result",
                {
                    "name": tc.name,
                    "ok": bool(raw_result.get("ok")),
                    "summary": _summarize_result(tc.name, llm_visible_result),
                    "duration_ms": duration_ms,
                    "result": llm_visible_result,
                },
            )
            fr_parts.append(
                {
                    "function_response": {
                        "id": tc.id,
                        "name": tc.name,
                        "response": llm_visible_result,
                    }
                }
            )

        history.append({"role": "user", "parts": fr_parts})
        await _save_message(db, chat_session.id, "user", fr_parts)

    # Safety stop after MAX_MODEL_CALLS_PER_TURN.
    fallback_msg = (
        "I hit the maximum number of steps for this turn. Please rephrase or confirm what you'd like next."
    )
    yield ("token", {"text": fallback_msg})
    yield ("done", {"session_id": str(chat_session.id)})


async def run_confirm_turn(
    *,
    db: AsyncSession,
    user: User,
    session_id: uuid.UUID,
    high_value: bool,
    mcp_client: MCPToolClient,
) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """Handle explicit Confirm button clicks via ``POST /api/chat/confirm``."""
    chat_session = (
        await db.execute(
            select(ChatSession).where(
                ChatSession.id == session_id,
                ChatSession.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if chat_session is None:
        yield ("error", {"code": "NOT_FOUND", "message": "Chat session not found."})
        yield ("done", {"session_id": str(session_id)})
        return

    yield ("session", {"session_id": str(chat_session.id)})
    t0 = time.monotonic()
    result = await execute_pending_approval(
        db, chat_session, mcp_client, high_value_confirmed=bool(high_value)
    )
    duration_ms = int((time.monotonic() - t0) * 1000)

    if result.get("code") == "HIGH_VALUE_NOT_CONFIRMED":
        yield (
            "confirm_required",
            {
                "session_id": str(chat_session.id),
                "requires_confirm_high_value": True,
                "reasons": [result["message"]],
            },
        )
        yield ("token", {"text": result["message"]})
        yield ("done", {"session_id": str(chat_session.id)})
        return

    yield (
        "tool_call",
        {"name": "place_order", "args": {"source": "confirm_button", "high_value": bool(high_value)}},
    )
    yield (
        "tool_result",
        {
            "name": "place_order",
            "ok": bool(result.get("ok")),
            "summary": _summarize_result("place_order", result),
            "duration_ms": duration_ms,
            "result": result,
        },
    )

    if result.get("ok"):
        yield ("order", result)
        msg = (
            f"Order confirmed! Order ID: {result['order_id']}. "
            f"Estimated delivery: {result['eta_minutes']} mins."
        )
        await _save_message(db, chat_session.id, "model", [{"text": msg}])
        yield ("token", {"text": msg})
    else:
        yield ("error", result)
        yield ("token", {"text": result.get("message", "Could not place the order.")})

    yield ("done", {"session_id": str(chat_session.id)})
