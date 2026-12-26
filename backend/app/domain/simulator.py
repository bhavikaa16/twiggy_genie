"""Deterministic order status simulator driven by elapsed time and SIM_SPEED."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from app.config import get_settings

# (stage_name, end_seconds_at_1x_speed). Final stage has None (terminal).
_STAGES: tuple[tuple[str, int | None], ...] = (
    ("PLACED", 60),
    ("ACCEPTED", 120),
    ("PREPARING", 210),
    ("OUT_FOR_DELIVERY", 330),
    ("DELIVERED", None),
)

_CANCELLABLE_STATUSES: frozenset[str] = frozenset({"PLACED", "ACCEPTED"})


def _effective_speed(sim_speed: float | None = None) -> float:
    speed = get_settings().sim_speed if sim_speed is None else sim_speed
    return speed if speed > 0 else 1.0


def compute_order_status(
    placed_at: datetime,
    cancelled_at: datetime | None,
    *,
    now: datetime | None = None,
    sim_speed: float | None = None,
) -> str:
    """Compute current order status from elapsed seconds divided by SIM_SPEED."""
    if cancelled_at is not None:
        return "CANCELLED"

    current_time = now if now is not None else datetime.now(timezone.utc)
    if placed_at.tzinfo is None:
        placed_at = placed_at.replace(tzinfo=timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)

    elapsed = max(0.0, (current_time - placed_at).total_seconds())
    speed = _effective_speed(sim_speed)

    for stage, end_sec in _STAGES:
        if end_sec is None or elapsed < (end_sec / speed):
            return stage
    return "DELIVERED"


def is_order_cancellable(
    placed_at: datetime,
    cancelled_at: datetime | None,
    *,
    now: datetime | None = None,
    sim_speed: float | None = None,
) -> bool:
    """Cancellation is allowed only while status is PLACED or ACCEPTED."""
    if cancelled_at is not None:
        return False
    status = compute_order_status(
        placed_at, cancelled_at, now=now, sim_speed=sim_speed
    )
    return status in _CANCELLABLE_STATUSES


def build_order_timeline(
    placed_at: datetime,
    cancelled_at: datetime | None,
    *,
    now: datetime | None = None,
    sim_speed: float | None = None,
) -> list[dict[str, Any]]:
    """Build a structured timeline list for REST tracking and SSE streams."""
    speed = _effective_speed(sim_speed)
    if placed_at.tzinfo is None:
        placed_at = placed_at.replace(tzinfo=timezone.utc)
    current_time = now if now is not None else datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)

    start_offsets = {
        "PLACED": 0.0,
        "ACCEPTED": 60.0 / speed,
        "PREPARING": 120.0 / speed,
        "OUT_FOR_DELIVERY": 210.0 / speed,
        "DELIVERED": 330.0 / speed,
    }
    elapsed = max(0.0, (current_time - placed_at).total_seconds())

    timeline: list[dict[str, Any]] = []
    for stage, _ in _STAGES:
        offset = start_offsets[stage]
        stage_time = placed_at + timedelta(seconds=offset)
        reached = cancelled_at is None and elapsed >= offset
        timeline.append(
            {
                "status": stage,
                "reached": reached,
                "at": stage_time.isoformat(),
            }
        )

    if cancelled_at is not None:
        if cancelled_at.tzinfo is None:
            cancelled_at = cancelled_at.replace(tzinfo=timezone.utc)
        timeline.append(
            {
                "status": "CANCELLED",
                "reached": True,
                "at": cancelled_at.isoformat(),
            }
        )

    return timeline
