"""Haversine ETA calculation and dataset-derived city-centre fallback coordinates."""

from __future__ import annotations

import json
import math
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from app.config import get_settings
from app.guardrails.normalize import normalize_city

EARTH_RADIUS_KM = 6371.0
DELIVERY_SPEED_KMPH = 25.0


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Return great-circle distance between two lat/lng points in kilometres."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_KM * c


def calculate_eta_minutes(
    prep_minutes: int,
    rest_lat: float,
    rest_lng: float,
    user_lat: float,
    user_lng: float,
) -> int:
    """Compute delivery ETA per MASTER_PLAN.md Section 9.

    eta = prep_minutes + ceil(haversine_km / 25 * 60)
    """
    distance_km = haversine_km(rest_lat, rest_lng, user_lat, user_lng)
    travel_minutes = math.ceil((distance_km / DELIVERY_SPEED_KMPH) * 60.0)
    return int(prep_minutes) + travel_minutes


@lru_cache(maxsize=4)
def _load_city_centres(restaurants_path: str) -> dict[str, tuple[float, float]]:
    path = Path(restaurants_path)
    with path.open(encoding="utf-8") as f:
        restaurants = json.load(f)

    coords: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for row in restaurants:
        coords[row["city"]].append((float(row["lat"]), float(row["lng"])))

    return {
        city: (
            sum(pt[0] for pt in pts) / len(pts),
            sum(pt[1] for pt in pts) / len(pts),
        )
        for city, pts in coords.items()
    }


def get_city_centre(city: str, data_dir: Path | None = None) -> tuple[float, float]:
    """Return (mean_lat, mean_lng) for a city computed from data/restaurants.json."""
    canonical = normalize_city(city)
    base_dir = data_dir if data_dir is not None else get_settings().data_dir
    restaurants_file = base_dir / "restaurants.json"
    centres = _load_city_centres(str(restaurants_file.resolve()))
    if canonical not in centres:
        raise ValueError(f"No restaurant coordinates found for city {canonical!r}")
    return centres[canonical]
