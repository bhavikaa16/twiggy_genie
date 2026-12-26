"""Deterministic budget and high-value confirmation checks."""

from __future__ import annotations

from app.config import get_settings

HIGH_VALUE_THRESHOLD_INR = 2000


def evaluate_high_value(
    total: int,
    default_budget: int | None,
    *,
    budget_confirm_on_default: bool | None = None,
) -> tuple[bool, list[str]]:
    """Determine whether an order requires explicit high-value confirmation.

    Triggered when:
      1) total > 2000, OR
      2) BUDGET_CONFIRM_ON_DEFAULT is enabled AND default_budget is set AND total > default_budget.
    """
    if budget_confirm_on_default is None:
        budget_confirm_on_default = get_settings().budget_confirm_on_default

    reasons: list[str] = []
    if total > HIGH_VALUE_THRESHOLD_INR:
        reasons.append(
            f"Order total ₹{total} exceeds the ₹{HIGH_VALUE_THRESHOLD_INR} high-value threshold."
        )
    if (
        budget_confirm_on_default
        and default_budget is not None
        and total > default_budget
    ):
        reasons.append(
            f"Order total ₹{total} exceeds your default budget of ₹{default_budget}."
        )
    return (len(reasons) > 0, reasons)


def exceeds_request_budget(total: int, max_cart_total: int | None) -> bool:
    """Return True if max_cart_total cap is violated."""
    return max_cart_total is not None and total > max_cart_total
