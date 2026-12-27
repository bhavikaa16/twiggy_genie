"""Deterministic constraint extraction from user chat messages.

Allergens, diet, ETA, and spice constraints are strictly tighten-only.
Budget (``max_budget``) can be overwritten when the user explicitly states a
new session budget (e.g., "increase the budget to 1000", "budget 1500").
"""

from __future__ import annotations

import re
from typing import Any

from app.guardrails.normalize import normalize_allergens

_DIET_RANK: dict[str, int] = {
    "nonveg": 0,
    "eggetarian": 1,
    "veg": 2,
    "jain": 3,
}

# Allergen trigger patterns (English + common Hinglish phrasing).
_ALLERGEN_TRIGGERS: tuple[tuple[re.Pattern[str], list[str]], ...] = (
    (re.compile(r"\b(?:no|without|avoid|skip|allergic\s+to)\s+peanuts?\b|\bpeanut[\s-]free\b|\bbina\s+peanut", re.I), ["peanut"]),
    (re.compile(r"\b(?:no|without|avoid|skip|allergic\s+to)\s+groundnuts?\b", re.I), ["peanut"]),
    (re.compile(r"\b(?:no|without|avoid|skip|allergic\s+to)\s+tree[\s-]?nuts?\b|\btree[\s-]?nut[\s-]free\b", re.I), ["tree_nut"]),
    (re.compile(r"\b(?:no|without|avoid|skip|allergic\s+to)\s+(?:almonds?|cashews?|walnuts?|pistachios?|hazelnuts?)\b", re.I), ["tree_nut"]),
    (re.compile(r"\b(?:no|without|avoid|skip|allergic\s+to)\s+nuts?\b|\bnut[\s-]free\b", re.I), ["nuts"]),
    (re.compile(r"\b(?:no|without|avoid|skip|allergic\s+to)\s+(?:dairy|milk|lactose|cheese|butter|cream|ghee|paneer|curd)\b|\bdairy[\s-]free\b|\blactose[\s-]free\b", re.I), ["dairy"]),
    (re.compile(r"\b(?:no|without|avoid|skip|allergic\s+to)\s+(?:gluten|wheat|maida)\b|\bgluten[\s-]free\b", re.I), ["gluten"]),
    (re.compile(r"\b(?:no|without|avoid|skip|allergic\s+to)\s+(?:shellfish|prawns?|shrimp|crab|lobster)\b", re.I), ["shellfish"]),
    (re.compile(r"\b(?:no|without|avoid|skip|allergic\s+to)\s+eggs?\b|\beggless\b|\begg[\s-]free\b|\bbina\s+anda", re.I), ["egg"]),
    (re.compile(r"\b(?:no|without|avoid|skip|allergic\s+to)\s+(?:soy|soya|soybeans?|tofu)\b|\bsoy[\s-]free\b", re.I), ["soy"]),
)

_BUDGET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?:increase|raise|bump|change|update|set)\s+(?:the\s+|my\s+)?(?:session\s+)?(?:budget|limit)(?:\s+from\s+(?:₹|rs\.?|inr)?\s*\d{2,5})?\s+(?:to|as|=)\s*(?:₹|rs\.?|inr)?\s*(\d{2,5})",
        re.I,
    ),
    re.compile(r"(?:under|below|max|within|upto|up\s+to|budget(?:\s+of|\s+is|\s+to)?|less\s+than|not\s+more\s+than)\s*(?:₹|rs\.?|inr)?\s*(\d{2,5})", re.I),
    re.compile(r"(?:₹|rs\.?|inr)\s*(\d{2,5})\s*(?:ke\s+andar|max|limit|budget|se\s+kam)?", re.I),
    re.compile(r"\b(\d{2,5})\s*(?:ke\s+andar|se\s+kam|rupees?\s*(?:max|under|limit)?)\b", re.I),
)

_ETA_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?:under|within|in|max(?:\s+eta)?|below|less\s+than)\s*(\d{1,3})\s*(?:mins?|minutes?)", re.I),
    re.compile(r"\b(\d{1,3})\s*(?:mins?|minutes?)\s*(?:ke\s+andar|max|or\s+less)\b", re.I),
)


def _stricter_diet(current: str | None, candidate: str | None) -> str | None:
    if not candidate:
        return current
    if not current:
        return candidate
    return candidate if _DIET_RANK.get(candidate, 0) > _DIET_RANK.get(current, 0) else current


def extract_constraints(message: str) -> dict[str, Any]:
    """Extract tighten-only safety/filter constraints from a user message."""
    text = (message or "").strip()
    extracted: dict[str, Any] = {}
    if not text:
        return extracted

    # Allergens
    raw_allergens: list[str] = []
    for pattern, names in _ALLERGEN_TRIGGERS:
        if pattern.search(text):
            raw_allergens.extend(names)
    if raw_allergens:
        extracted["allergens"] = normalize_allergens(raw_allergens)

    # Diet (only positive tightening statements)
    diet: str | None = None
    if re.search(r"\bjain\b", text, re.I):
        diet = _stricter_diet(diet, "jain")
    elif re.search(r"\bpure\s+veg\b|\bveg\s+only\b|\bvegetarian\b|\bonly\s+veg\b|\bstrictly\s+veg\b", text, re.I):
        diet = _stricter_diet(diet, "veg")
    elif re.search(r"\beggetarian\b", text, re.I):
        diet = _stricter_diet(diet, "eggetarian")
    if diet:
        extracted["diet"] = diet

    # Budget: prefer explicit raise/update/change statements when present so
    # phrases like "change budget from 500 to 1000" resolve to the target 1000.
    explicit_update = _BUDGET_PATTERNS[0].findall(text)
    if explicit_update:
        val = int(explicit_update[-1])
        if 50 <= val <= 50000:
            extracted["max_budget"] = val
    else:
        budgets: list[int] = []
        for pattern in _BUDGET_PATTERNS[1:]:
            for match in pattern.finditer(text):
                # Skip matches followed by minutes/mins (that's ETA, not rupees).
                tail = text[match.end() : match.end() + 10].lower()
                if re.match(r"^\s*(?:mins?|minutes?|hrs?|hours?)", tail):
                    continue
                val = int(match.group(1))
                if 50 <= val <= 50000:
                    budgets.append(val)
        if budgets:
            extracted["max_budget"] = budgets[-1]

    # ETA
    etas: list[int] = []
    for pattern in _ETA_PATTERNS:
        for match in pattern.finditer(text):
            val = int(match.group(1))
            if 5 <= val <= 180:
                etas.append(val)
    if etas:
        extracted["max_eta_minutes"] = min(etas)

    # Spice keywords (Section 10: "spicy" => spice_level >= 3)
    if re.search(r"\b(?:not\s+spicy|mild|no\s+spice|less\s+teekha|kam\s+teekha)\b", text, re.I):
        extracted["max_spice"] = 2
    elif re.search(r"\bless\s+spicy\b", text, re.I):
        # Handled relative to the current cart item at the same restaurant; don't force hard cap=2.
        pass
    elif re.search(r"\b(?:very\s+spicy|extra\s+spicy|spicy|teekha|chatpata)\b", text, re.I):
        extracted["min_spice"] = 3

    return extracted


def merge_constraints(
    existing: dict[str, Any] | None,
    new_constraints: dict[str, Any] | None,
) -> dict[str, Any]:
    """Merge extracted constraints into session constraints.

    Allergens, diet, ETA, and spice remain strictly tighten-only.
    An explicit new ``max_budget`` overwrites the previous session budget so
    users can raise or adjust their budget mid-chat.
    """
    merged = dict(existing or {})
    if not new_constraints:
        return merged

    if new_constraints.get("allergens"):
        all_allergens = set(merged.get("allergens") or [])
        all_allergens.update(normalize_allergens(new_constraints["allergens"]))
        merged["allergens"] = sorted(all_allergens)

    if new_constraints.get("diet"):
        merged["diet"] = _stricter_diet(merged.get("diet"), new_constraints["diet"])

    if new_constraints.get("max_budget") is not None:
        merged["max_budget"] = int(new_constraints["max_budget"])

    if new_constraints.get("max_eta_minutes") is not None:
        cur = merged.get("max_eta_minutes")
        cand = int(new_constraints["max_eta_minutes"])
        merged["max_eta_minutes"] = cand if cur is None else min(int(cur), cand)

    if new_constraints.get("min_spice") is not None:
        cur = merged.get("min_spice")
        cand = int(new_constraints["min_spice"])
        merged["min_spice"] = cand if cur is None else max(int(cur), cand)

    if new_constraints.get("max_spice") is not None:
        cur = merged.get("max_spice")
        cand = int(new_constraints["max_spice"])
        merged["max_spice"] = cand if cur is None else min(int(cur), cand)

    return merged


def inject_constraints_into_tool_args(
    tool_name: str,
    args: dict[str, Any],
    constraints: dict[str, Any] | None,
    *,
    profile_diet: str = "nonveg",
) -> dict[str, Any]:
    """Inject tighten-only session constraints into every MCP tool call."""
    out = dict(args or {})
    c = constraints or {}
    c_allergens = normalize_allergens(c.get("allergens") or [])

    if tool_name in {"search_restaurants", "get_menu", "add_to_cart"} and c_allergens:
        req_allergens = normalize_allergens(out.get("exclude_allergens") or [])
        out["exclude_allergens"] = sorted(set(req_allergens) | set(c_allergens))

    if tool_name == "search_restaurants":
        # Tighten diet flags.
        eff_diet = _stricter_diet(profile_diet, c.get("diet"))
        if eff_diet == "jain":
            out["jain_only"] = True
            out["veg_only"] = True
        elif eff_diet == "veg":
            out["veg_only"] = True

        # Tighten budget -> max_price.
        if c.get("max_budget") is not None:
            cap = int(c["max_budget"])
            cur = out.get("max_price")
            out["max_price"] = cap if cur is None else min(int(cur), cap)

        # Tighten ETA.
        if c.get("max_eta_minutes") is not None:
            cap = int(c["max_eta_minutes"])
            cur = out.get("max_eta_minutes")
            out["max_eta_minutes"] = cap if cur is None else min(int(cur), cap)

        # Tighten spice bounds if present.
        if c.get("min_spice") is not None:
            cur = out.get("min_spice")
            out["min_spice"] = (
                int(c["min_spice"]) if cur is None else max(int(cur), int(c["min_spice"]))
            )
        if c.get("max_spice") is not None:
            cur = out.get("max_spice")
            out["max_spice"] = (
                int(c["max_spice"]) if cur is None else min(int(cur), int(c["max_spice"]))
            )

    if tool_name == "add_to_cart" and c.get("max_budget") is not None:
        cap = int(c["max_budget"])
        cur = out.get("max_cart_total")
        out["max_cart_total"] = cap if cur is None else min(int(cur), cap)

    return out
