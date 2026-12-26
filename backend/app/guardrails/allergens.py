"""Deterministic allergen guardrails (overlap + egg allergy blocking veg_type=egg)."""

from __future__ import annotations

from collections.abc import Iterable

from app.guardrails.normalize import normalize_allergens


def effective_allergens(
    profile_allergens: Iterable[str] | None,
    extra_allergens: Iterable[str] | None = None,
) -> list[str]:
    """Union of profile allergens and normalized request-level exclusions.

    Request-level exclusions can only tighten (add) restrictions, never remove them.
    """
    merged = set(normalize_allergens(profile_allergens))
    if extra_allergens:
        merged.update(normalize_allergens(extra_allergens))
    return sorted(merged)


def check_allergens_allowed(
    user_allergens: Iterable[str] | None,
    dish_allergens: Iterable[str] | None,
    dish_veg_type: str,
) -> tuple[bool, list[str], list[str]]:
    """Check whether a dish is safe against the user's allergen set.

    Returns (allowed, matched_allergens, block_reasons).
    Per MASTER_PLAN.md Section 8, an egg allergy also blocks ``veg_type == 'egg'``.
    """
    blocked_set = set(user_allergens or [])
    dish_set = set(dish_allergens or [])
    matched = sorted(blocked_set & dish_set)

    # Belt-and-suspenders rule: egg allergy blocks any veg_type='egg' dish even if
    # 'egg' were missing from the dish's allergen array.
    if "egg" in blocked_set and dish_veg_type == "egg" and "egg" not in matched:
        matched.append("egg")
        matched.sort()

    reasons = [f"ALLERGEN_BLOCKED:{name}" for name in matched]
    return (len(matched) == 0, matched, reasons)
