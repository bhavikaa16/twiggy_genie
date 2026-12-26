"""Phase 2 MCP server tests: Bearer auth, exactly 8 tools, full end-to-end tool calls."""

from __future__ import annotations

import json
import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import decode_access_token
from app.db.models import User
from scripts.seed import seed_database

EXPECTED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


async def _mcp_rpc(
    client: AsyncClient,
    token: str,
    method: str,
    params: dict[str, Any] | None = None,
    req_id: int = 1,
) -> dict[str, Any]:
    resp = await client.post(
        "/mcp",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        },
        json={
            "jsonrpc": "2.0",
            "id": req_id,
            "method": method,
            "params": params or {},
        },
    )
    assert resp.status_code == 200, f"MCP {method} failed ({resp.status_code}): {resp.text}"
    return resp.json()


def _extract_tool_json(rpc_response: dict[str, Any]) -> dict[str, Any]:
    result = rpc_response["result"]
    if "structuredContent" in result and isinstance(result["structuredContent"], dict):
        return result["structuredContent"]
    text = result["content"][0]["text"]
    return json.loads(text)


async def test_mcp_requires_bearer_token(client: AsyncClient) -> None:
    no_auth = await client.post(
        "/mcp",
        headers={"Accept": "application/json, text/event-stream"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
    )
    assert no_auth.status_code == 401

    bad_auth = await client.post(
        "/mcp",
        headers={
            "Authorization": "Bearer invalid-token",
            "Accept": "application/json, text/event-stream",
        },
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
    )
    assert bad_auth.status_code == 401


async def test_mcp_exposes_exact_eight_tools_and_full_order_flow(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    await seed_database(db_session)

    tok_resp = await client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 1000},
    )
    assert tok_resp.status_code == 200
    token = tok_resp.json()["token"]
    user_id = uuid.UUID(decode_access_token(token)["sub"])

    try:
        # 1. initialize + tools/list
        init = await _mcp_rpc(
            client,
            token,
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "1.0"},
            },
            req_id=1,
        )
        assert "serverInfo" in init["result"]

        tools_list = await _mcp_rpc(client, token, "tools/list", {}, req_id=2)
        tool_names = {t["name"] for t in tools_list["result"]["tools"]}
        assert tool_names == EXPECTED_TOOLS
        assert len(tool_names) == 8

        # 2. search_restaurants
        search_rpc = await _mcp_rpc(
            client,
            token,
            "tools/call",
            {"name": "search_restaurants", "arguments": {"limit": 3}},
            req_id=3,
        )
        search_data = _extract_tool_json(search_rpc)
        assert search_data["ok"] is True
        assert len(search_data["restaurants"]) >= 1
        rest = search_data["restaurants"][0]
        assert rest["description"].startswith("<untrusted_restaurant_data>")

        # 3. get_menu
        menu_rpc = await _mcp_rpc(
            client,
            token,
            "tools/call",
            {"name": "get_menu", "arguments": {"restaurant_id": rest["id"]}},
            req_id=4,
        )
        menu_data = _extract_tool_json(menu_rpc)
        assert menu_data["ok"] is True
        safe_dish = next(d for d in menu_data["dishes"] if d["allowed"] is True)

        # 4. add_to_cart
        add_rpc = await _mcp_rpc(
            client,
            token,
            "tools/call",
            {"name": "add_to_cart", "arguments": {"dish_id": safe_dish["dish_id"], "quantity": 1}},
            req_id=5,
        )
        add_data = _extract_tool_json(add_rpc)
        assert add_data["ok"] is True and add_data["total"] == safe_dish["price"]

        # 5. view_cart
        cart_rpc = await _mcp_rpc(
            client,
            token,
            "tools/call",
            {"name": "view_cart", "arguments": {}},
            req_id=6,
        )
        cart_data = _extract_tool_json(cart_rpc)
        assert cart_data["ok"] is True and len(cart_data["items"]) == 1

        # 6. preview_order
        prev_rpc = await _mcp_rpc(
            client,
            token,
            "tools/call",
            {"name": "preview_order", "arguments": {}},
            req_id=7,
        )
        prev_data = _extract_tool_json(prev_rpc)
        assert prev_data["ok"] is True
        conf_id = prev_data["confirmation_id"]

        # 7. place_order
        place_rpc = await _mcp_rpc(
            client,
            token,
            "tools/call",
            {
                "name": "place_order",
                "arguments": {"confirmation_id": conf_id, "confirm_high_value": False},
            },
            req_id=8,
        )
        place_data = _extract_tool_json(place_rpc)
        assert place_data["ok"] is True
        order_id = place_data["order_id"]

        # 8. track_order
        track_rpc = await _mcp_rpc(
            client,
            token,
            "tools/call",
            {"name": "track_order", "arguments": {"order_id": order_id}},
            req_id=9,
        )
        track_data = _extract_tool_json(track_rpc)
        assert track_data["ok"] is True and track_data["status"] == "PLACED"

        # 9. cancel_order
        cancel_rpc = await _mcp_rpc(
            client,
            token,
            "tools/call",
            {"name": "cancel_order", "arguments": {"order_id": order_id}},
            req_id=10,
        )
        cancel_data = _extract_tool_json(cancel_rpc)
        assert cancel_data["ok"] is True and cancel_data["status"] == "CANCELLED"
    finally:
        await db_session.execute(delete(User).where(User.id == user_id))
        await db_session.commit()
