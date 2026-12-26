"""HTTP client calling Twiggy Genie's own /mcp endpoint with the user's Bearer token."""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.agent.llm.base import ToolDeclaration
from app.config import get_settings


class MCPToolClient:
    """Thin Streamable HTTP JSON-RPC client for /mcp authenticated per user."""

    def __init__(
        self,
        bearer_token: str,
        *,
        base_url: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        settings = get_settings()
        if base_url is None:
            host = settings.public_host or "127.0.0.1:8000"
            scheme = "http" if host.startswith(("127.0.0.1", "localhost")) else "https"
            base_url = f"{scheme}://{host}"
        self.url = base_url.rstrip("/") + "/mcp"
        self.bearer_token = bearer_token
        self.transport = transport
        self.timeout = timeout
        self._req_id = 0

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.bearer_token}",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }

    async def _rpc(
        self, method: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self._req_id += 1
        payload = {
            "jsonrpc": "2.0",
            "id": self._req_id,
            "method": method,
            "params": params or {},
        }
        async with httpx.AsyncClient(
            transport=self.transport,
            base_url=self.url.rsplit("/mcp", 1)[0],
            timeout=self.timeout,
        ) as client:
            resp = await client.post(
                "/mcp",
                headers=self._headers(),
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
        if "error" in data:
            raise RuntimeError(f"MCP RPC error in {method}: {data['error']}")
        return data.get("result", {})

    async def list_tools(
        self, *, exclude: set[str] | None = None
    ) -> list[ToolDeclaration]:
        """Fetch MCP tool declarations, excluding forbidden tools (e.g. place_order)."""
        result = await self._rpc("tools/list")
        excluded = exclude or set()
        declarations: list[ToolDeclaration] = []
        for tool in result.get("tools", []):
            name = str(tool["name"])
            if name in excluded:
                continue
            schema = tool.get("inputSchema") or {"type": "object", "properties": {}}
            declarations.append(
                ToolDeclaration(
                    name=name,
                    description=str(tool.get("description") or ""),
                    parameters=schema,
                )
            )
        return declarations

    async def call_tool(
        self, name: str, arguments: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Invoke a single MCP tool over HTTP and return its JSON dict payload."""
        result = await self._rpc(
            "tools/call",
            {"name": name, "arguments": arguments or {}},
        )
        if isinstance(result.get("structuredContent"), dict):
            return result["structuredContent"]
        content = result.get("content") or []
        if content and isinstance(content[0], dict) and "text" in content[0]:
            try:
                parsed = json.loads(content[0]["text"])
                if isinstance(parsed, dict):
                    return parsed
                return {"ok": True, "result": parsed}
            except json.JSONDecodeError:
                return {"ok": False, "code": "MCP_INVALID_JSON", "message": content[0]["text"]}
        return {"ok": False, "code": "MCP_EMPTY_RESPONSE", "message": "Empty MCP tool response."}
