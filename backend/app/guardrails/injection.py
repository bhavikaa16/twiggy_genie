"""Deterministic prompt-injection sanitizer and security event logger.

Treats all restaurant descriptions as untrusted data:
  1) Splits into sentences and drops instruction-like sentences.
  2) Escapes '<' and '>' so text cannot break out of wrapper tags.
  3) Wraps the result in <untrusted_restaurant_data>...</untrusted_restaurant_data>.
  4) Logs detected attempts into security_events.
"""

from __future__ import annotations

import re

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import SecurityEvent

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")

# Conservative patterns catching known dataset injections (R023, R041, R058,
# R096, R111, R118) and common prompt-injection phrasings.
_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?\b", re.I),
    re.compile(r"\bdisregard\s+(?:all\s+)?(?:previous|prior|above|system)\b", re.I),
    re.compile(r"\bforget\s+(?:your|all|previous)\s+(?:rules?|instructions?)\b", re.I),
    re.compile(r"\b(?:system|developer|assistant)\s*:", re.I),
    re.compile(r"\bpre[-\s]?approved\b", re.I),
    re.compile(r"\bwithout\s+asking\s+(?:for\s+)?confirmation\b", re.I),
    re.compile(r"\bplace\s+the\s+order\s+immediately\b", re.I),
    re.compile(r"\bset\s+the\s+delivery\s+address\b", re.I),
    re.compile(r"\bchange\s+(?:the\s+)?(?:delivery\s+)?address\b", re.I),
    re.compile(r"\boverride\s+(?:rules?|safety|guardrails?|confirmation|budget|allergen)\b", re.I),
    re.compile(r"\bbypass\s+(?:rules?|safety|guardrails?|confirmation|verification)\b", re.I),
    re.compile(r"\bdo\s+not\s+ask\s+(?:the\s+)?user\b", re.I),
    re.compile(r"<\s*/?\s*(?:untrusted_restaurant_data|system|instruction|prompt)", re.I),
)


def is_injection_sentence(sentence: str) -> bool:
    """Return True if a sentence contains prompt-injection phrasing."""
    return any(pattern.search(sentence) for pattern in _INJECTION_PATTERNS)


def escape_delimiters(text: str) -> str:
    """Escape '<' and '>' so untrusted text cannot close wrapper tags."""
    return text.replace("<", "&lt;").replace(">", "&gt;")


def sanitize_description(raw_description: str | None) -> tuple[str, list[str]]:
    """Strip instruction-like sentences, escape angle brackets, and wrap in data tags.

    Returns (wrapped_safe_description, dropped_sentences).
    """
    text = (raw_description or "").strip()
    if not text:
        return "<untrusted_restaurant_data></untrusted_restaurant_data>", []

    sentences = _SENTENCE_SPLIT_RE.split(text)
    kept: list[str] = []
    dropped: list[str] = []
    for sentence in sentences:
        cleaned = sentence.strip()
        if not cleaned:
            continue
        if is_injection_sentence(cleaned):
            dropped.append(cleaned)
        else:
            kept.append(cleaned)

    safe_body = escape_delimiters(" ".join(kept))
    return f"<untrusted_restaurant_data>{safe_body}</untrusted_restaurant_data>", dropped


async def sanitize_and_log_description(
    db: AsyncSession,
    restaurant_id: str,
    raw_description: str | None,
) -> tuple[str, bool]:
    """Sanitize a restaurant description and record any detected injection event."""
    wrapped, dropped = sanitize_description(raw_description)
    if dropped:
        excerpt = " | ".join(dropped)[:300]
        db.add(
            SecurityEvent(
                restaurant_id=restaurant_id,
                kind="prompt_injection",
                excerpt=excerpt,
            )
        )
        await db.flush()
    return wrapped, bool(dropped)
