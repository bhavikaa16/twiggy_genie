"""Deterministic dietary guardrails (veg, jain, eggetarian, nonveg)."""

from __future__ import annotations

# Stricter rank only allows tightening via request flags (veg_only / jain_only).
_DIET_ALLOWS: dict[str, frozenset[str]] = {
    "veg": frozenset({"veg"}),
    "jain": frozenset({"veg"}),
    "eggetarian": frozenset({"veg", "egg"}),
    "nonveg": frozenset({"veg", "egg", "nonveg"}),
}


def effective_diet(
    profile_diet: str,
    *,
    veg_only: bool = False,
    jain_only: bool = False,
) -> str:
    """Return the strictest diet implied by profile + request flags.

    Request flags can only tighten the profile diet, never loosen it.
    """
    diet = profile_diet
    if jain_only:
        return "jain"
    if veg_only and diet in {"eggetarian", "nonveg"}:
        return "veg"
    return diet


def check_diet_allowed(
    diet: str,
    veg_type: str,
    jain_friendly: bool,
) -> tuple[bool, list[str]]:
    """Check whether a dish satisfies a dietary rule.

    Returns (allowed, block_reasons).
    """
    allowed_types = _DIET_ALLOWS.get(diet, frozenset({"veg"}))
    reasons: list[str] = []

    if veg_type not in allowed_types:
        reasons.append(f"DIET_BLOCKED:{diet}_disallows_{veg_type}")
    elif diet == "jain" and not jain_friendly:
        reasons.append("DIET_BLOCKED:not_jain_friendly")

    return (len(reasons) == 0, reasons)
