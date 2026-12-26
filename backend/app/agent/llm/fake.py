"""Deterministic fake LLM adapter for fast, zero-quota pytest runs."""

from __future__ import annotations

import copy
from collections.abc import Callable, Sequence
from typing import Any

from app.agent.llm.base import LLMResponse, ToolDeclaration, LLMAdapter

ResponderFn = Callable[
    [str, list[dict[str, Any]], list[ToolDeclaration]],
    LLMResponse,
]


class FakeLLMAdapter(LLMAdapter):
    """Mock LLM adapter returning queued responses or calling a responder function.

    Records every call (deep-copied) so tests can assert tool allowlists and that
    secrets such as ``confirmation_id`` never reach the model.
    """

    def __init__(
        self,
        responses: Sequence[LLMResponse] | None = None,
        *,
        responder: ResponderFn | None = None,
    ) -> None:
        self._queue: list[LLMResponse] = list(responses or [])
        self._responder = responder
        self.calls: list[dict[str, Any]] = []

    async def generate(
        self,
        *,
        system_instruction: str,
        messages: list[dict[str, Any]],
        tools: list[ToolDeclaration],
    ) -> LLMResponse:
        self.calls.append(
            {
                "system_instruction": system_instruction,
                "messages": copy.deepcopy(messages),
                "tools": [t.name for t in tools],
            }
        )
        if self._responder is not None:
            return self._responder(system_instruction, messages, tools)
        if not self._queue:
            return LLMResponse(
                text="I'm done checking.",
                tool_calls=[],
                raw_parts=[{"text": "I'm done checking."}],
                model="fake",
            )
        resp = self._queue.pop(0)
        if not resp.raw_parts:
            parts: list[dict[str, Any]] = []
            if resp.text:
                parts.append({"text": resp.text})
            for tc in resp.tool_calls:
                parts.append(
                    {
                        "function_call": {
                            "id": tc.id,
                            "name": tc.name,
                            "args": tc.args,
                        }
                    }
                )
            resp.raw_parts = parts
        if not resp.model:
            resp.model = "fake"
        return resp
