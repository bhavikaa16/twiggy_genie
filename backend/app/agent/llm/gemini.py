"""Google Gemini adapter (`google-genai>=3.0`) with pacing, retry, and fallback.

Rules from MASTER_PLAN.md Section 2:
  - Never send ``temperature``, ``top_p``, or ``top_k``.
  - Use ``thinking_level`` (never ``thinking_budget``).
  - Preserve model content parts unmodified (including ``thought_signature``).
  - Pace every call with ``LLM_MIN_INTERVAL_SECONDS`` and retry 429/5xx with backoff.
"""

from __future__ import annotations

import asyncio
import re
import time
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.agent.llm.base import (
    LLMAdapter,
    LLMResponse,
    LLMUsage,
    QuotaExhaustedError,
    ToolCall,
    ToolDeclaration,
)
from app.config import get_settings

_RETRY_DELAY_RE = re.compile(r"retry\s+(?:in|after)\s+(\d+(?:\.\d+)?)\s*s", re.I)

# Module-level pacer shared across turns to respect AI Studio RPM limits.
_last_call_ts: float = 0.0
_pace_lock = asyncio.Lock()


def _is_daily_quota_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(
        marker in msg
        for marker in (
            "perday",
            "per_day",
            "per day",
            "daily quota",
            "quota exceeded for metric",
            "generaterequestsperday",
        )
    )


def _extract_retry_delay(exc: Exception, attempt: int) -> float:
    match = _RETRY_DELAY_RE.search(str(exc))
    if match:
        return min(60.0, max(1.0, float(match.group(1))))
    return min(30.0, 2.0 ** (attempt + 1))


def _messages_to_contents(messages: list[dict[str, Any]]) -> list[types.Content]:
    """Convert stored JSON chat history into google-genai Content objects.

    Model parts are validated directly from their saved JSON dicts so
    ``thought_signature`` round-trips verbatim.
    """
    contents: list[types.Content] = []
    for msg in messages:
        role = str(msg.get("role", "user"))
        genai_role = "model" if role in {"model", "assistant"} else "user"
        raw_parts = msg.get("parts") or []
        parts: list[types.Part] = []
        for p in raw_parts:
            if not isinstance(p, dict):
                parts.append(types.Part(text=str(p)))
                continue
            if "function_response" in p and isinstance(p["function_response"], dict):
                fr = p["function_response"]
                parts.append(
                    types.Part(
                        function_response=types.FunctionResponse(
                            id=fr.get("id"),
                            name=fr["name"],
                            response=fr.get("response")
                            if isinstance(fr.get("response"), dict)
                            else {"result": fr.get("response")},
                        )
                    )
                )
            elif "thought_signature" in p or "function_call" in p or "thought" in p:
                parts.append(types.Part.model_validate(p))
            elif "text" in p:
                parts.append(types.Part(text=str(p["text"])))
            else:
                parts.append(types.Part.model_validate(p))
        if parts:
            contents.append(types.Content(role=genai_role, parts=parts))
    return contents


class GeminiLLMAdapter(LLMAdapter):
    """Async adapter calling Gemini models via the official google-genai SDK."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        fallback_model: str | None = None,
        min_interval_seconds: float | None = None,
        max_retries: int = 2,
    ) -> None:
        settings = get_settings()
        self.api_key = api_key if api_key is not None else settings.gemini_api_key
        if not self.api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured.")
        self.model = model or settings.llm_model
        self.fallback_model = fallback_model or settings.llm_fallback_model
        self.min_interval_seconds = (
            settings.llm_min_interval_seconds
            if min_interval_seconds is None
            else float(min_interval_seconds)
        )
        self.max_retries = max_retries
        self._client = genai.Client(api_key=self.api_key)

    async def _pace(self) -> None:
        global _last_call_ts
        if self.min_interval_seconds <= 0:
            return
        async with _pace_lock:
            now = time.monotonic()
            wait = self.min_interval_seconds - (now - _last_call_ts)
            if wait > 0:
                await asyncio.sleep(wait)
            _last_call_ts = time.monotonic()

    def _build_config(
        self, system_instruction: str, tools: list[ToolDeclaration]
    ) -> types.GenerateContentConfig:
        declarations = [
            types.FunctionDeclaration(
                name=t.name,
                description=t.description,
                parameters_json_schema=t.parameters,
            )
            for t in tools
        ]
        # Intentionally omit temperature, top_p, and top_k (MASTER_PLAN Section 2).
        return types.GenerateContentConfig(
            system_instruction=system_instruction,
            tools=[types.Tool(function_declarations=declarations)] if declarations else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(
                disable=True
            ),
            thinking_config=types.ThinkingConfig(
                thinking_level=types.ThinkingLevel.LOW
            ),
        )

    async def _invoke_model(
        self,
        model_name: str,
        contents: list[types.Content],
        config: types.GenerateContentConfig,
    ) -> types.GenerateContentResponse:
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            await self._pace()
            try:
                return await self._client.aio.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=config,
                )
            except genai_errors.APIError as exc:
                last_exc = exc
                code = getattr(exc, "code", None)
                if code == 429 and _is_daily_quota_error(exc):
                    raise QuotaExhaustedError(
                        f"Daily Gemini quota exhausted for {model_name}: {exc}"
                    ) from exc
                if code in {429, 500, 502, 503, 504} and attempt < self.max_retries:
                    await asyncio.sleep(_extract_retry_delay(exc, attempt))
                    continue
                raise
        assert last_exc is not None
        raise last_exc

    async def generate(
        self,
        *,
        system_instruction: str,
        messages: list[dict[str, Any]],
        tools: list[ToolDeclaration],
    ) -> LLMResponse:
        contents = _messages_to_contents(messages)
        config = self._build_config(system_instruction, tools)

        models_to_try = [self.model]
        if self.fallback_model and self.fallback_model != self.model:
            models_to_try.append(self.fallback_model)

        response: types.GenerateContentResponse | None = None
        used_model = self.model
        last_error: Exception | None = None

        for idx, model_name in enumerate(models_to_try):
            try:
                response = await self._invoke_model(model_name, contents, config)
                used_model = model_name
                break
            except QuotaExhaustedError:
                if idx == len(models_to_try) - 1:
                    raise
            except genai_errors.APIError as exc:
                last_error = exc
                if idx == len(models_to_try) - 1:
                    raise

        if response is None:
            raise last_error or RuntimeError("No response from Gemini adapter.")

        raw_parts: list[dict[str, Any]] = []
        text_chunks: list[str] = []
        tool_calls: list[ToolCall] = []

        if response.candidates and response.candidates[0].content:
            for part in response.candidates[0].content.parts or []:
                # Preserve exact JSON structure (including thought_signature).
                raw_parts.append(part.model_dump(mode="json", exclude_none=True))
                if getattr(part, "thought", False):
                    continue
                if part.text:
                    text_chunks.append(part.text)
                if part.function_call is not None:
                    fc = part.function_call
                    tool_calls.append(
                        ToolCall(
                            id=fc.id or f"call_{len(tool_calls) + 1}",
                            name=fc.name or "",
                            args=dict(fc.args or {}),
                        )
                    )

        usage_meta = response.usage_metadata
        usage = LLMUsage(
            input_tokens=int(getattr(usage_meta, "prompt_token_count", 0) or 0),
            output_tokens=int(getattr(usage_meta, "candidates_token_count", 0) or 0),
        )
        return LLMResponse(
            text="".join(text_chunks).strip(),
            tool_calls=tool_calls,
            raw_parts=raw_parts,
            usage=usage,
            model=used_model,
        )
