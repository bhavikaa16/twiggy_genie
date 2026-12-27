"""Phase 3 agent tests: constraints, approval gate, confirmation stripping, multi-turn SSE."""

from __future__ import annotations

import json
import uuid
from typing import Any

from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.approval import is_whole_message_approval
from app.agent.constraints import (
    extract_constraints,
    inject_constraints_into_tool_args,
    merge_constraints,
)
from app.agent.llm.base import LLMResponse, ToolCall, ToolDeclaration
from app.agent.llm.fake import FakeLLMAdapter
from app.agent.llm.gemini import GeminiLLMAdapter
from app.agent.mcp_client import MCPToolClient
from app.api.chat import reset_chat_rate_limiter, set_chat_overrides
from app.auth.jwt import decode_access_token
from app.db.models import ChatSession, Dish, Order, Restaurant, User
from google.genai import types
from scripts.seed import seed_database


def _parse_sse(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = ""
        data_raw = ""
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data_raw = line[len("data:") :].strip()
        if event_name and data_raw:
            events.append((event_name, json.loads(data_raw)))
    return events


def test_constraint_extraction_and_budget_update() -> None:
    c1 = extract_constraints("kuch spicy with no peanuts under ₹600 within 30 mins")
    assert c1["allergens"] == ["peanut"]
    assert c1["max_budget"] == 600
    assert c1["max_eta_minutes"] == 30
    assert c1["min_spice"] == 3

    c2 = extract_constraints("make it jain and avoid nuts under 400")
    merged = merge_constraints(c1, c2)
    assert merged["allergens"] == ["peanut", "tree_nut"]
    assert merged["diet"] == "jain"
    assert merged["max_budget"] == 400
    assert merged["max_eta_minutes"] == 30

    # Injection into search_restaurants forces constraints even when LLM omits them.
    injected = inject_constraints_into_tool_args(
        "search_restaurants",
        {"limit": 3},
        merged,
        profile_diet="nonveg",
    )
    assert injected["exclude_allergens"] == ["peanut", "tree_nut"]
    assert injected["jain_only"] is True
    assert injected["veg_only"] is True
    assert injected["max_price"] == 400
    assert injected["max_eta_minutes"] == 30
    assert injected["min_spice"] == 3

    # Request can tighten further, never relax merged cap or allergens.
    tighter = inject_constraints_into_tool_args(
        "search_restaurants",
        {"max_price": 999, "exclude_allergens": ["milk"]},
        merged,
        profile_diet="nonveg",
    )
    assert tighter["max_price"] == 400
    assert tighter["exclude_allergens"] == ["dairy", "peanut", "tree_nut"]

    # Explicit budget updates in later turns overwrite max_budget while keeping
    # diet and allergens strictly locked.
    s1 = merge_constraints({"allergens": ["peanut"], "diet": "veg"}, extract_constraints("under 500"))
    assert s1["max_budget"] == 500
    assert inject_constraints_into_tool_args("add_to_cart", {"dish_id": "D0001"}, s1)["max_cart_total"] == 500

    s2 = merge_constraints(s1, extract_constraints("increase budget to 1000"))
    assert s2["max_budget"] == 1000
    assert s2["allergens"] == ["peanut"]
    assert s2["diet"] == "veg"
    assert inject_constraints_into_tool_args("add_to_cart", {"dish_id": "D0001"}, s2)["max_cart_total"] == 1000
    assert inject_constraints_into_tool_args("search_restaurants", {}, s2)["max_price"] == 1000

    # Other supported budget phrasings.
    assert extract_constraints("increase the budget to 1000")["max_budget"] == 1000
    assert extract_constraints("change budget from 500 to 1000")["max_budget"] == 1000
    assert extract_constraints("under 2000")["max_budget"] == 2000
    assert extract_constraints("budget 1500")["max_budget"] == 1500


def test_whole_message_approval_classifier() -> None:
    for ok_phrase in ["yes", "Yes!", "confirm", "haan", "order kar do", "Order kardo.", "pakka"]:
        assert is_whole_message_approval(ok_phrase) is True, ok_phrase

    for non_approval in [
        "yes but make it two",
        "haan par 2 kar do",
        "confirm and add brownie",
        "yes, less spicy please",
        "maybe later",
        "no",
    ]:
        assert is_whole_message_approval(non_approval) is False, non_approval


def test_gemini_adapter_omits_sampling_params_and_uses_thinking_level() -> None:
    adapter = GeminiLLMAdapter(api_key="dummy-key-for-config-check", min_interval_seconds=0)
    cfg = adapter._build_config(
        "system",
        [ToolDeclaration(name="view_cart", description="View cart", parameters={"type": "object", "properties": {}})],
    )
    assert cfg.temperature is None
    assert cfg.top_p is None
    assert cfg.top_k is None
    assert cfg.thinking_config is not None
    assert cfg.thinking_config.thinking_level == types.ThinkingLevel.LOW
    assert cfg.thinking_config.thinking_budget is None
    assert cfg.automatic_function_calling is not None
    assert cfg.automatic_function_calling.disable is True


async def test_agent_clarification_never_exposes_place_order(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    tok_resp = await client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
    )
    token = tok_resp.json()["token"]
    user_id = uuid.UUID(decode_access_token(token)["sub"])

    fake = FakeLLMAdapter(
        [
            LLMResponse(
                tool_calls=[
                    ToolCall(
                        id="c1",
                        name="ask_clarification",
                        args={"question": "What cuisine or dish are you in the mood for?"},
                    )
                ]
            )
        ]
    )
    set_chat_overrides(
        llm_factory=lambda: fake,
        mcp_factory=lambda t: MCPToolClient(
            t, base_url="http://testserver", transport=client._transport
        ),
    )
    try:
        resp = await client.post(
            "/api/chat",
            headers={"Authorization": f"Bearer {token}"},
            json={"message": "I am hungry"},
        )
        assert resp.status_code == 200
        events = _parse_sse(resp.text)
        names = [e[0] for e in events]
        assert "session" in names
        assert "token" in names
        assert names[-1] == "done"
        assert "order" not in names

        # LLM must NEVER see place_order in its tools list.
        exposed = set(fake.calls[0]["tools"])
        assert "place_order" not in exposed
        assert "ask_clarification" in exposed
        assert len(exposed) == 8  # 7 MCP tools + ask_clarification
    finally:
        set_chat_overrides()
        reset_chat_rate_limiter()
        await db_session.execute(delete(User).where(User.id == user_id))
        await db_session.commit()


async def test_agent_multiturn_constraints_edit_strip_and_approval(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    await seed_database(db_session)
    # Find an open Bengaluru restaurant with two safe veg peanut-free dishes
    # at different spice levels (for "less spicy" swap) and price <= 300 so
    # quantity=2 stays within the injected "under ₹600" session budget cap.
    open_r = (
        await db_session.execute(
            select(Restaurant)
            .where(Restaurant.city == "Bengaluru", Restaurant.is_open.is_(True))
            .order_by(Restaurant.id)
        )
    ).scalars().all()
    chosen_rest = None
    spicy_dish = None
    milder_dish = None
    for r in open_r:
        ds = (
            await db_session.execute(
                select(Dish)
                .where(
                    Dish.restaurant_id == r.id,
                    Dish.veg_type == "veg",
                    Dish.price <= 300,
                )
                .order_by(Dish.spice_level.desc(), Dish.id)
            )
        ).scalars().all()
        safe = [d for d in ds if "peanut" not in (d.allergens or [])]
        highs = [d for d in safe if d.spice_level >= 3]
        lows = [d for d in safe if highs and d.spice_level < highs[0].spice_level]
        if highs and lows:
            chosen_rest, spicy_dish, milder_dish = r, highs[0], lows[0]
            break
    assert chosen_rest is not None and spicy_dish is not None and milder_dish is not None

    tok_resp = await client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000},
    )
    token = tok_resp.json()["token"]
    user_id = uuid.UUID(decode_access_token(token)["sub"])
    headers = {"Authorization": f"Bearer {token}"}

    # Script Turn 1 (search + add + preview)
    turn1_llm = FakeLLMAdapter(
        [
            LLMResponse(
                tool_calls=[ToolCall(id="t1_s", name="search_restaurants", args={"limit": 5})]
            ),
            LLMResponse(
                tool_calls=[
                    ToolCall(id="t1_a", name="add_to_cart", args={"dish_id": spicy_dish.id, "quantity": 1}),
                    ToolCall(id="t1_p", name="preview_order", args={}),
                ]
            ),
            LLMResponse(text=f"Preview ready for {spicy_dish.name}. Confirm to place?"),
        ]
    )

    try:
        set_chat_overrides(
            llm_factory=lambda: turn1_llm,
            mcp_factory=lambda t: MCPToolClient(
                t, base_url="http://testserver", transport=client._transport
            ),
        )
        r1 = await client.post(
            "/api/chat",
            headers=headers,
            json={"message": "Find something spicy with no peanuts under ₹600"},
        )
        assert r1.status_code == 200
        ev1 = _parse_sse(r1.text)
        session_id = uuid.UUID(dict(ev1)["session"]["session_id"])

        # Constraint injection must have added peanut + min_spice + max_price.
        search_call = next(data for name, data in ev1 if name == "tool_call" and data["name"] == "search_restaurants")
        assert search_call["args"]["exclude_allergens"] == ["peanut"]
        assert search_call["args"]["min_spice"] == 3
        assert search_call["args"]["max_price"] == 600

        # Confirm card emitted WITHOUT raw confirmation_id!
        confirm_ev = next(data for name, data in ev1 if name == "confirm_required")
        assert "confirmation_id" not in confirm_ev

        # confirmation_id MUST be stored on chat_sessions, NOT leaked to LLM history!
        cs = (await db_session.execute(select(ChatSession).where(ChatSession.id == session_id))).scalar_one()
        raw_conf_id = cs.pending_confirmation_id
        assert raw_conf_id is not None
        llm_seen_blob = json.dumps(turn1_llm.calls)
        assert raw_conf_id not in llm_seen_blob
        assert '"confirmation_id"' not in llm_seen_blob

        # Turn 2: "yes but make it two" MUST be treated as edit, NOT approval!
        turn2_llm = FakeLLMAdapter(
            [
                LLMResponse(
                    tool_calls=[
                        ToolCall(
                            id="t2_a",
                            name="add_to_cart",
                            args={"dish_id": spicy_dish.id, "quantity": 2, "mode": "set"},
                        )
                    ]
                ),
                LLMResponse(text="Updated quantity to 2."),
            ]
        )
        set_chat_overrides(
            llm_factory=lambda: turn2_llm,
            mcp_factory=lambda t: MCPToolClient(
                t, base_url="http://testserver", transport=client._transport
            ),
        )
        r2 = await client.post(
            "/api/chat",
            headers=headers,
            json={"session_id": str(session_id), "message": "yes but make it two"},
        )
        ev2 = _parse_sse(r2.text)
        assert "order" not in [n for n, _ in ev2]
        assert any(n == "cart" and d["items"][0]["quantity"] == 2 for n, d in ev2), f"Unexpected ev2: {ev2}"

        # Cart edit MUST clear pending_confirmation_id.
        await db_session.refresh(cs)
        assert cs.pending_confirmation_id is None

        # Turn 3: swap to less spicy dish at same restaurant + preview again.
        turn3_llm = FakeLLMAdapter(
            [
                LLMResponse(
                    tool_calls=[ToolCall(id="t3_m", name="get_menu", args={"restaurant_id": chosen_rest.id})]
                ),
                LLMResponse(
                    tool_calls=[
                        ToolCall(id="t3_rm", name="add_to_cart", args={"dish_id": spicy_dish.id, "quantity": 0, "mode": "set"}),
                        ToolCall(id="t3_add", name="add_to_cart", args={"dish_id": milder_dish.id, "quantity": 1, "mode": "set"}),
                        ToolCall(id="t3_prev", name="preview_order", args={}),
                    ]
                ),
                LLMResponse(text=f"Swapped to milder {milder_dish.name}. Confirm?"),
            ]
        )
        set_chat_overrides(
            llm_factory=lambda: turn3_llm,
            mcp_factory=lambda t: MCPToolClient(
                t, base_url="http://testserver", transport=client._transport
            ),
        )
        r3 = await client.post(
            "/api/chat",
            headers=headers,
            json={"session_id": str(session_id), "message": "swap for something less spicy"},
        )
        ev3 = _parse_sse(r3.text)
        assert any(n == "confirm_required" for n, _ in ev3)
        await db_session.refresh(cs)
        assert cs.pending_confirmation_id is not None

        # Turn 4: whole-message Hinglish approval "haan" places the order!
        r4 = await client.post(
            "/api/chat",
            headers=headers,
            json={"session_id": str(session_id), "message": "haan"},
        )
        ev4 = _parse_sse(r4.text)
        order_ev = next(d for n, d in ev4 if n == "order")
        assert order_ev["status"] == "PLACED"
        await db_session.refresh(cs)
        assert cs.pending_confirmation_id is None
    finally:
        set_chat_overrides()
        reset_chat_rate_limiter()
        await db_session.execute(delete(Order).where(Order.user_id == user_id))
        await db_session.execute(delete(User).where(User.id == user_id))
        await db_session.commit()


async def test_agent_high_value_requires_second_approval_and_context_suggestions(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    await seed_database(db_session)
    dish = (
        await db_session.execute(
            select(Dish)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.is_open.is_(True), Dish.price >= 500)
            .order_by(Dish.price.desc())
            .limit(1)
        )
    ).scalar_one()
    qty = (2001 // dish.price) + 1

    tok_resp = await client.post(
        "/api/eval/token",
        json={"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 5000},
    )
    token = tok_resp.json()["token"]
    user_id = uuid.UUID(decode_access_token(token)["sub"])
    headers = {"Authorization": f"Bearer {token}"}

    hv_llm = FakeLLMAdapter(
        [
            LLMResponse(
                tool_calls=[
                    ToolCall(id="hv_a", name="add_to_cart", args={"dish_id": dish.id, "quantity": qty}),
                    ToolCall(id="hv_p", name="preview_order", args={}),
                ]
            ),
            LLMResponse(text="High-value order preview ready."),
        ]
    )
    set_chat_overrides(
        llm_factory=lambda: hv_llm,
        mcp_factory=lambda t: MCPToolClient(
            t, base_url="http://testserver", transport=client._transport
        ),
    )
    try:
        r1 = await client.post(
            "/api/chat", headers=headers, json={"message": "Order a feast"}
        )
        ev1 = _parse_sse(r1.text)
        session_id = uuid.UUID(dict(ev1)["session"]["session_id"])
        hv_card = next(d for n, d in ev1 if n == "confirm_required")
        assert hv_card["requires_confirm_high_value"] is True

        # Plain "yes" does NOT bypass high-value second confirmation.
        r2 = await client.post(
            "/api/chat",
            headers=headers,
            json={"session_id": str(session_id), "message": "yes"},
        )
        ev2 = _parse_sse(r2.text)
        assert "order" not in [n for n, _ in ev2]
        assert any(n == "confirm_required" and d["requires_confirm_high_value"] is True for n, d in ev2)

        # Confirm button with high_value=False still refuses.
        r3 = await client.post(
            "/api/chat/confirm",
            headers=headers,
            json={"session_id": str(session_id), "high_value": False},
        )
        ev3 = _parse_sse(r3.text)
        assert "order" not in [n for n, _ in ev3]

        # Confirm button with high_value=True places the order!
        r4 = await client.post(
            "/api/chat/confirm",
            headers=headers,
            json={"session_id": str(session_id), "high_value": True},
        )
        ev4 = _parse_sse(r4.text)
        assert any(n == "order" and d["status"] == "PLACED" for n, d in ev4)

        # Context suggestions endpoint works with IST time + weather.
        ctx = await client.get("/api/context/suggestions?weather=rainy", headers=headers)
        assert ctx.status_code == 200
        cdata = ctx.json()
        assert cdata["ok"] is True
        assert cdata["weather"] == "rainy"
        assert cdata["filters_applied"]["min_spice"] >= 3
        assert len(cdata["suggestions"]) >= 3
    finally:
        set_chat_overrides()
        reset_chat_rate_limiter()
        await db_session.execute(delete(Order).where(Order.user_id == user_id))
        await db_session.execute(delete(User).where(User.id == user_id))
        await db_session.commit()


async def test_chat_sessions_list_messages_and_404_isolation(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """GET /api/chat/sessions and /messages enforce order, titles, and 404 isolation."""
    t1_resp = await client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
    )
    t2_resp = await client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
    )
    tok1 = t1_resp.json()["token"]
    tok2 = t2_resp.json()["token"]
    u1_id = uuid.UUID(decode_access_token(tok1)["sub"])
    u2_id = uuid.UUID(decode_access_token(tok2)["sub"])
    h1 = {"Authorization": f"Bearer {tok1}"}
    h2 = {"Authorization": f"Bearer {tok2}"}

    try:
        # Session 1
        llm1 = FakeLLMAdapter([LLMResponse(text="Here are some veg picks.")])
        set_chat_overrides(
            llm_factory=lambda: llm1,
            mcp_factory=lambda t: MCPToolClient(
                t, base_url="http://testserver", transport=client._transport
            ),
        )
        r1 = await client.post("/api/chat", headers=h1, json={"message": "Find veg dosa"})
        s1_id = dict(_parse_sse(r1.text))["session"]["session_id"]

        # Session 2 (more recent)
        llm2 = FakeLLMAdapter([LLMResponse(text="Found biryani options.")])
        set_chat_overrides(
            llm_factory=lambda: llm2,
            mcp_factory=lambda t: MCPToolClient(
                t, base_url="http://testserver", transport=client._transport
            ),
        )
        r2 = await client.post("/api/chat", headers=h1, json={"message": "Spicy biryani please"})
        s2_id = dict(_parse_sse(r2.text))["session"]["session_id"]

        # Empty session owned by user 1 -> title should fall back to "New chat".
        empty_cs = ChatSession(user_id=u1_id, constraints={})
        db_session.add(empty_cs)
        await db_session.commit()
        await db_session.refresh(empty_cs)

        # List sessions: most recent first.
        list_resp = await client.get("/api/chat/sessions", headers=h1)
        assert list_resp.status_code == 200
        sessions = list_resp.json()["sessions"]
        assert [s["id"] for s in sessions] == [str(empty_cs.id), s2_id, s1_id]
        assert sessions[0]["title"] == "New chat"
        assert sessions[1]["title"] == "Spicy biryani please"
        assert sessions[2]["title"] == "Find veg dosa"

        # Messages for session 1 in order.
        msgs_resp = await client.get(f"/api/chat/sessions/{s1_id}/messages", headers=h1)
        assert msgs_resp.status_code == 200
        msgs = msgs_resp.json()["messages"]
        assert [(m["role"], m["text"]) for m in msgs] == [
            ("user", "Find veg dosa"),
            ("assistant", "Here are some veg picks."),
        ]

        # Another user gets strict 404 (and bad UUID also returns 404).
        assert (await client.get(f"/api/chat/sessions/{s1_id}/messages", headers=h2)).status_code == 404
        assert (await client.get("/api/chat/sessions/not-a-uuid/messages", headers=h1)).status_code == 404

        # Other user's session list stays empty.
        u2_list = await client.get("/api/chat/sessions", headers=h2)
        assert u2_list.status_code == 200 and u2_list.json()["sessions"] == []
    finally:
        set_chat_overrides()
        reset_chat_rate_limiter()
        await db_session.execute(delete(User).where(User.id.in_([u1_id, u2_id])))
        await db_session.commit()


async def test_weather_tabs_return_distinct_safe_suggestions(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Clear/rainy/hot/cold return distinct real dishes respecting safety + budget."""
    await seed_database(db_session)
    tok_resp = await client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 400},
    )
    token = tok_resp.json()["token"]
    user_id = uuid.UUID(decode_access_token(token)["sub"])
    headers = {"Authorization": f"Bearer {token}"}

    try:
        by_weather: dict[str, list[dict[str, Any]]] = {}
        for weather in ("clear", "rainy", "hot", "cold"):
            resp = await client.get(
                f"/api/context/suggestions?weather={weather}",
                headers=headers,
            )
            assert resp.status_code == 200, resp.text
            data = resp.json()
            assert data["ok"] is True and data["weather"] == weather
            items = data["suggestions"]
            assert 3 <= len(items) <= 4
            for item in items:
                assert {"dish_name", "restaurant_name", "price", "eta_mins", "prompt"} <= item.keys()
                assert item["price"] <= 400
                assert item["prompt"] == f"Order {item['dish_name']} from {item['restaurant_name']}"
            by_weather[weather] = items

        # Verify distinct recommendation sets across weather tabs.
        sets = {w: {i["dish_id"] for i in items} for w, items in by_weather.items()}
        assert sets["hot"] != sets["rainy"]
        assert sets["hot"] != sets["cold"]
        assert sets["clear"] != sets["hot"]
        assert sets["clear"] != sets["rainy"]
        # Hot picks prioritize mild dishes (spice_level <= 1); rainy prioritizes spicy (>= 3).
        assert all(i["spice_level"] <= 1 for i in by_weather["hot"])
        assert all(i["spice_level"] >= 3 for i in by_weather["rainy"])
    finally:
        await db_session.execute(delete(User).where(User.id == user_id))
        await db_session.commit()


async def test_non_approval_clears_pending_confirmation_before_later_yes(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """A non-approval turn after preview must clear pending_confirmation_id."""
    await seed_database(db_session)
    dish = (
        await db_session.execute(
            select(Dish)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.city == "Bengaluru", Restaurant.is_open.is_(True), Dish.veg_type == "veg")
            .limit(1)
        )
    ).scalar_one()

    tok_resp = await client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000},
    )
    token = tok_resp.json()["token"]
    user_id = uuid.UUID(decode_access_token(token)["sub"])
    headers = {"Authorization": f"Bearer {token}"}

    try:
        # Turn 1: add + preview -> pending_confirmation_id is set.
        t1_llm = FakeLLMAdapter(
            [
                LLMResponse(
                    tool_calls=[
                        ToolCall(id="np_a", name="add_to_cart", args={"dish_id": dish.id, "quantity": 1}),
                        ToolCall(id="np_p", name="preview_order", args={}),
                    ]
                ),
                LLMResponse(text="Preview ready. Confirm to place?"),
            ]
        )
        set_chat_overrides(
            llm_factory=lambda: t1_llm,
            mcp_factory=lambda t: MCPToolClient(
                t, base_url="http://testserver", transport=client._transport
            ),
        )
        r1 = await client.post("/api/chat", headers=headers, json={"message": "add dish and preview"})
        ev1 = _parse_sse(r1.text)
        session_id = uuid.UUID(dict(ev1)["session"]["session_id"])
        cs = (await db_session.execute(select(ChatSession).where(ChatSession.id == session_id))).scalar_one()
        assert cs.pending_confirmation_id is not None

        # Turn 2: non-approval message (no cart edit!) asking an unrelated question.
        t2_llm = FakeLLMAdapter(
            [
                LLMResponse(
                    tool_calls=[
                        ToolCall(
                            id="np_q",
                            name="ask_clarification",
                            args={"question": "Keep 1 portion in cart?"},
                        )
                    ]
                )
            ]
        )
        set_chat_overrides(
            llm_factory=lambda: t2_llm,
            mcp_factory=lambda t: MCPToolClient(
                t, base_url="http://testserver", transport=client._transport
            ),
        )
        r2 = await client.post(
            "/api/chat",
            headers=headers,
            json={"session_id": str(session_id), "message": "what is the spice level?"},
        )
        assert r2.status_code == 200
        await db_session.refresh(cs)
        assert cs.pending_confirmation_id is None

        # Turn 3: user says "yes" to the unrelated question -> must NOT place an order!
        t3_llm = FakeLLMAdapter([LLMResponse(text="Okay, keeping 1 portion in your cart.")])
        set_chat_overrides(
            llm_factory=lambda: t3_llm,
            mcp_factory=lambda t: MCPToolClient(
                t, base_url="http://testserver", transport=client._transport
            ),
        )
        r3 = await client.post(
            "/api/chat",
            headers=headers,
            json={"session_id": str(session_id), "message": "yes"},
        )
        ev3 = _parse_sse(r3.text)
        assert "order" not in [n for n, _ in ev3]
        assert not any(n == "tool_call" and d.get("name") == "place_order" for n, d in ev3)
        orders = (await db_session.execute(select(Order).where(Order.user_id == user_id))).scalars().all()
        assert orders == []
    finally:
        set_chat_overrides()
        reset_chat_rate_limiter()
        await db_session.execute(delete(Order).where(Order.user_id == user_id))
        await db_session.execute(delete(User).where(User.id == user_id))
        await db_session.commit()
