"""Deterministic normalization for allergens, cities, and diets.

Unknown allergens, cities, or diets raise HTTP 422 (AppError).
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from app.errors import AppError

CANONICAL_ALLERGENS: frozenset[str] = frozenset(
    {"dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"}
)

ALLERGEN_ALIASES: dict[str, tuple[str, ...]] = {
    # Peanut
    "peanut": ("peanut",),
    "peanuts": ("peanut",),
    "groundnut": ("peanut",),
    "groundnuts": ("peanut",),
    # Tree nuts
    "tree_nut": ("tree_nut",),
    "tree_nuts": ("tree_nut",),
    "treenut": ("tree_nut",),
    "treenuts": ("tree_nut",),
    "almond": ("tree_nut",),
    "almonds": ("tree_nut",),
    "cashew": ("tree_nut",),
    "cashews": ("tree_nut",),
    "walnut": ("tree_nut",),
    "walnuts": ("tree_nut",),
    "pistachio": ("tree_nut",),
    "pistachios": ("tree_nut",),
    "hazelnut": ("tree_nut",),
    "hazelnuts": ("tree_nut",),
    "pecan": ("tree_nut",),
    "pecans": ("tree_nut",),
    "macadamia": ("tree_nut",),
    # Ambiguous "nuts" conservatively expands to BOTH peanut and tree_nut.
    "nut": ("peanut", "tree_nut"),
    "nuts": ("peanut", "tree_nut"),
    # Dairy
    "dairy": ("dairy",),
    "milk": ("dairy",),
    "lactose": ("dairy",),
    "cheese": ("dairy",),
    "butter": ("dairy",),
    "cream": ("dairy",),
    "ghee": ("dairy",),
    "curd": ("dairy",),
    "yogurt": ("dairy",),
    "yoghurt": ("dairy",),
    "paneer": ("dairy",),
    # Gluten
    "gluten": ("gluten",),
    "wheat": ("gluten",),
    "flour": ("gluten",),
    "maida": ("gluten",),
    "barley": ("gluten",),
    "rye": ("gluten",),
    # Shellfish
    "shellfish": ("shellfish",),
    "shell_fish": ("shellfish",),
    "prawn": ("shellfish",),
    "prawns": ("shellfish",),
    "shrimp": ("shellfish",),
    "shrimps": ("shellfish",),
    "crab": ("shellfish",),
    "lobster": ("shellfish",),
    # Egg
    "egg": ("egg",),
    "eggs": ("egg",),
    # Soy
    "soy": ("soy",),
    "soya": ("soy",),
    "soybean": ("soy",),
    "soybeans": ("soy",),
    "tofu": ("soy",),
}

CANONICAL_CITIES: frozenset[str] = frozenset(
    {"Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"}
)

CITY_ALIASES: dict[str, str] = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "bengalore": "Bengaluru",
    "blr": "Bengaluru",
    "chennai": "Chennai",
    "madras": "Chennai",
    "maa": "Chennai",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "delhi ncr": "Delhi",
    "ncr": "Delhi",
    "del": "Delhi",
    "hyderabad": "Hyderabad",
    "hyd": "Hyderabad",
    "secunderabad": "Hyderabad",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "bom": "Mumbai",
    "pune": "Pune",
    "poona": "Pune",
    "pnq": "Pune",
}

CANONICAL_DIETS: frozenset[str] = frozenset({"veg", "jain", "eggetarian", "nonveg"})

DIET_ALIASES: dict[str, str] = {
    "veg": "veg",
    "vegetarian": "veg",
    "pure veg": "veg",
    "jain": "jain",
    "jain friendly": "jain",
    "eggetarian": "eggetarian",
    "eggitarian": "eggetarian",
    "ovo vegetarian": "eggetarian",
    "egg": "eggetarian",
    "nonveg": "nonveg",
    "non veg": "nonveg",
    "nonvegetarian": "nonveg",
    "non vegetarian": "nonveg",
}


def _clean_key(raw: str) -> str:
    return re.sub(r"[\s\-_]+", " ", raw.strip().lower())


def normalize_allergens(allergens: Iterable[str] | None) -> list[str]:
    """Normalize allergen strings to canonical sorted unique values.

    Raises AppError(422) if any allergen is unrecognized.
    """
    if not allergens:
        return []

    normalized: set[str] = set()
    unknown: list[str] = []

    for item in allergens:
        if not isinstance(item, str):
            unknown.append(str(item))
            continue
        cleaned = _clean_key(item)
        if not cleaned:
            continue
        underscore_key = cleaned.replace(" ", "_")
        mapped = ALLERGEN_ALIASES.get(underscore_key) or ALLERGEN_ALIASES.get(cleaned)
        if mapped is None:
            unknown.append(item)
            continue
        normalized.update(mapped)

    if unknown:
        raise AppError(
            code="UNKNOWN_ALLERGEN",
            message=f"Unknown allergen(s): {', '.join(unknown)}.",
            status_code=422,
            details={
                "unknown": unknown,
                "allowed": sorted(CANONICAL_ALLERGENS),
            },
        )

    return sorted(normalized)


def normalize_city(city: str) -> str:
    """Normalize a city name or alias to its canonical dataset name.

    Raises AppError(422) if the city is not supported.
    """
    if not isinstance(city, str) or not city.strip():
        raise AppError(
            code="UNKNOWN_CITY",
            message="City must be a non-empty string.",
            status_code=422,
            details={"allowed": sorted(CANONICAL_CITIES)},
        )

    key = _clean_key(city)
    canonical = CITY_ALIASES.get(key)
    if canonical is None:
        raise AppError(
            code="UNKNOWN_CITY",
            message=f"Unknown city: {city!r}.",
            status_code=422,
            details={"city": city, "allowed": sorted(CANONICAL_CITIES)},
        )
    return canonical


def normalize_diet(diet: str) -> str:
    """Normalize a diet string to one of veg, jain, eggetarian, nonveg.

    Raises AppError(422) if unrecognized.
    """
    if not isinstance(diet, str) or not diet.strip():
        raise AppError(
            code="UNKNOWN_DIET",
            message="Diet must be a non-empty string.",
            status_code=422,
            details={"allowed": sorted(CANONICAL_DIETS)},
        )

    key = _clean_key(diet)
    canonical = DIET_ALIASES.get(key)
    if canonical is None:
        raise AppError(
            code="UNKNOWN_DIET",
            message=f"Unknown diet: {diet!r}.",
            status_code=422,
            details={"diet": diet, "allowed": sorted(CANONICAL_DIETS)},
        )
    return canonical
