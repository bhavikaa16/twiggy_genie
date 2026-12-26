"""Base interface and normalized data types for LLM adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class ToolDeclaration:
    """JSON-schema tool declaration passed to the LLM."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(slots=True)
class ToolCall:
    """A single function/tool call requested by the model."""

    id: str
    name: str
    args: dict[str, Any]


@dataclass(slots=True)
class LLMUsage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass(slots=True)
class LLMResponse:
    """Normalized model turn output with round-trippable raw parts."""

    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw_parts: list[dict[str, Any]] = field(default_factory=list)
    usage: LLMUsage = field(default_factory=LLMUsage)
    model: str = ""


class QuotaExhaustedError(RuntimeError):
    """Raised when daily LLM quota is exhausted so callers can stop cleanly."""


class LLMAdapter(ABC):
    """Abstract adapter used by Genie's agent loop."""

    @abstractmethod
    async def generate(
        self,
        *,
        system_instruction: str,
        messages: list[dict[str, Any]],
        tools: list[ToolDeclaration],
    ) -> LLMResponse:
        """Execute one model turn and return normalized text, tool calls, and raw parts."""
