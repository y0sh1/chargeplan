"""Car charge-limit helpers."""

from __future__ import annotations

import math
from dataclasses import dataclass

from .const import (
    CHARGE_LIMIT_ABOVE_MAX,
    CHARGE_LIMIT_AUTO_RAISE_DISABLED,
    CHARGE_LIMIT_READ_ONLY,
    CHARGE_LIMIT_SERVICE_FAILED,
)


@dataclass(slots=True)
class ChargeLimitDecision:
    """Result of comparing the calendar target with the car charge limit."""

    effective_target: float | None
    raise_to: float | None
    warning: bool
    reason: str | None


def next_valid_step(target: float, minimum: float, maximum: float, step: float) -> float | None:
    """Return the lowest valid step that is greater than or equal to target."""
    if target > maximum:
        return None
    if step <= 0:
        step = 1.0
    if target <= minimum:
        return minimum
    steps = math.ceil((target - minimum) / step - 1e-9)
    value = minimum + steps * step
    if value > maximum + 1e-9:
        return None
    # Avoid floating point noise such as 80.0000001
    return round(value, 6)


def evaluate_charge_limit(
    *,
    calendar_target: float | None,
    car_limit: float | None,
    entity_domain: str | None,
    auto_raise: bool,
    minimum: float = 0.0,
    maximum: float = 100.0,
    step: float = 1.0,
    service_failed: bool = False,
) -> ChargeLimitDecision:
    """Decide whether to keep, raise, or cap the car charge limit."""
    if calendar_target is None:
        return ChargeLimitDecision(None, None, False, None)
    if car_limit is None or entity_domain is None:
        return ChargeLimitDecision(calendar_target, None, False, None)
    if calendar_target <= car_limit:
        return ChargeLimitDecision(calendar_target, None, False, None)

    if entity_domain == "number" and auto_raise and not service_failed:
        raised = next_valid_step(calendar_target, minimum, maximum, step)
        if raised is None:
            return ChargeLimitDecision(car_limit, None, True, CHARGE_LIMIT_ABOVE_MAX)
        return ChargeLimitDecision(calendar_target, raised, False, None)

    if service_failed:
        reason = CHARGE_LIMIT_SERVICE_FAILED
    elif entity_domain == "sensor":
        reason = CHARGE_LIMIT_READ_ONLY
    elif calendar_target > maximum:
        reason = CHARGE_LIMIT_ABOVE_MAX
    else:
        reason = CHARGE_LIMIT_AUTO_RAISE_DISABLED
    return ChargeLimitDecision(car_limit, None, True, reason)
