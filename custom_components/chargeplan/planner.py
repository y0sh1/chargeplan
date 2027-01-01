"""Pure charging schedule planner, boost, and fail-safe logic."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from homeassistant.util import dt as dt_util

from .const import (
    FAILSAFE_INSUFFICIENT_TIME,
    FAILSAFE_MISSING_PRICES,
    FALLBACK_IDLE,
    FALLBACK_MINIMUM_SOC,
    FALLBACK_NEGATIVE_PRICE_ONLY,
    MODE_BOOST,
    MODE_DYNAMIC_PLANNED,
    MODE_FAILSAFE,
    MODE_HOLDING,
    MODE_IDLE,
    MODE_NEGATIVE_PRICE,
    MODE_TARGET_REACHED,
    MODE_TOP_OFF,
)
from .price_adapters.base import PriceAdapter, PriceSlot


@dataclass(slots=True)
class TopOffState:
    """Resolved delayed top-off phase for the current control cycle."""

    active: bool
    phase: str | None
    hold_soc: float | None
    start: datetime | None
    planning_target: float | None
    planning_deadline: datetime | None


def resolve_top_off(
    *,
    enabled: bool,
    hold_soc: float,
    current_soc: float | None,
    target_soc: float | None,
    deadline: datetime | None,
    now: datetime,
    battery_kwh: float,
    efficiency: float,
    phases: int,
    voltage: float,
    max_current: float,
    ready_before: timedelta,
    min_lead: timedelta,
    precondition_lead: timedelta | None = None,
    taper_start_soc: float = 90.0,
    taper_power_factor: float = 0.5,
) -> TopOffState:
    """Split a high calendar target into a hold phase and a late top-off window."""
    inactive = TopOffState(False, None, None, None, target_soc, deadline)
    if (
        not enabled
        or target_soc is None
        or deadline is None
        or hold_soc <= 0
        or target_soc <= hold_soc
    ):
        return inactive

    duration = timedelta(
        hours=tapered_duration_hours(
            current_soc=hold_soc,
            target_soc=target_soc,
            battery_kwh=battery_kwh,
            efficiency=efficiency,
            power_kw=charging_power_kw(phases, voltage, max_current),
            taper_start_soc=taper_start_soc,
            taper_power_factor=taper_power_factor,
        )
    )
    lead = duration + ready_before
    if min_lead > lead:
        lead = min_lead
    if precondition_lead is not None and precondition_lead > lead:
        lead = precondition_lead
    start = deadline - lead
    if current_soc is not None and current_soc >= target_soc:
        phase = None
        planning_target = target_soc
        planning_deadline = deadline
    elif now >= start:
        phase = "top_off"
        planning_target = target_soc
        planning_deadline = deadline
    elif current_soc is not None and current_soc >= hold_soc:
        phase = "holding"
        planning_target = hold_soc
        planning_deadline = start
    else:
        phase = "to_hold"
        planning_target = hold_soc
        planning_deadline = start
    return TopOffState(True, phase, hold_soc, start, planning_target, planning_deadline)


@dataclass(slots=True)
class PlanResult:
    """Output of the schedule planner."""

    mode: str
    planned_slots: list[PriceSlot] = field(default_factory=list)
    estimated_cost: float | None = None
    energy_kwh: float = 0.0
    duration_hours: float = 0.0
    slots_needed: int = 0
    charge_now: bool = False
    failsafe_reason: str | None = None
    target_soc: float | None = None
    prices_cover_deadline: bool = True


def charging_power_kw(phases: int, voltage: float, current_a: float) -> float:
    """Return charging power in kW."""
    return max(phases, 1) * voltage * current_a / 1000.0


def energy_needed_kwh(
    target_soc: float,
    current_soc: float,
    battery_kwh: float,
    efficiency: float,
) -> float:
    """Return energy that must be delivered to reach the target SoC."""
    if target_soc <= current_soc or battery_kwh <= 0:
        return 0.0
    safe_efficiency = efficiency if efficiency > 0 else 1.0
    return (target_soc - current_soc) / 100.0 * battery_kwh / safe_efficiency


def duration_hours(energy_kwh: float, power_kw: float) -> float:
    """Convert energy to charging duration."""
    if energy_kwh <= 0 or power_kw <= 0:
        return 0.0
    return energy_kwh / power_kw


def tapered_duration_hours(
    *,
    current_soc: float,
    target_soc: float,
    battery_kwh: float,
    efficiency: float,
    power_kw: float,
    taper_start_soc: float = 100.0,
    taper_power_factor: float = 1.0,
) -> float:
    """Estimate charge time with full power below taper start and reduced power above it."""
    if target_soc <= current_soc or power_kw <= 0:
        return 0.0
    factor = taper_power_factor if 0 < taper_power_factor <= 1 else 1.0
    start = max(current_soc, 0.0)
    end = min(target_soc, 100.0)
    taper_at = min(max(taper_start_soc, 0.0), 100.0)
    full_end = min(end, taper_at)
    hours = 0.0
    if full_end > start:
        hours += duration_hours(
            energy_needed_kwh(full_end, start, battery_kwh, efficiency),
            power_kw,
        )
    taper_from = max(start, taper_at)
    if end > taper_from:
        hours += duration_hours(
            energy_needed_kwh(end, taper_from, battery_kwh, efficiency),
            power_kw * factor,
        )
    return hours


def slots_needed(duration: float, slot_duration: timedelta) -> int:
    """Return the number of price slots required, rounded up."""
    hours = slot_duration.total_seconds() / 3600.0
    if duration <= 0 or hours <= 0:
        return 0
    return math.ceil(duration / hours - 1e-12)


def median_slot_duration(slots: list[PriceSlot]) -> timedelta:
    """Return a representative slot duration."""
    if not slots:
        return timedelta(hours=1)
    durations = sorted(slot.duration for slot in slots if slot.duration.total_seconds() > 0)
    if not durations:
        return timedelta(hours=1)
    return durations[len(durations) // 2]


def slots_before_deadline(
    slots: list[PriceSlot], now: datetime, deadline: datetime
) -> list[PriceSlot]:
    """Return slots that overlap [now, deadline)."""
    return [slot for slot in slots if slot.end > now and slot.start < deadline]


def select_cheapest_slots(slots: list[PriceSlot], count: int) -> list[PriceSlot]:
    """Select the cheapest slots; ties keep earlier slots first."""
    if count <= 0:
        return []
    ranked = sorted(slots, key=lambda slot: (slot.price_eur_per_kwh, slot.start))
    chosen = ranked[:count]
    chosen.sort(key=lambda slot: slot.start)
    return chosen


def estimate_cost(slots: list[PriceSlot], power_kw: float) -> float:
    """Estimate session cost from planned slots and charging power."""
    total = 0.0
    for slot in slots:
        hours = slot.duration.total_seconds() / 3600.0
        total += slot.price_eur_per_kwh * power_kw * hours
    return round(total, 4)


def current_price(slots: list[PriceSlot], now: datetime) -> float | None:
    """Return the price of the slot containing now."""
    adapter = PriceAdapterImpl()
    slot = adapter.current_slot(slots, now)
    return None if slot is None else slot.price_eur_per_kwh


def prices_cover_deadline(
    slots: list[PriceSlot], now: datetime, deadline: datetime | None
) -> bool:
    """Return True when price data covers now until the deadline."""
    if deadline is None:
        return bool(slots)
    return PriceAdapterImpl().covers_range(slots, now, deadline)


class PriceAdapterImpl(PriceAdapter):
    """Tiny adapter used only for coverage helpers."""

    name = "coverage"

    def parse(self, state, options=None):  # noqa: ANN001
        return []


def resolve_effective_target(
    *,
    calendar_target: float | None,
    fallback: str,
    fallback_min_soc: float,
    current_soc: float | None,
) -> float | None:
    """Return the planning target from the calendar or fallback rules."""
    if calendar_target is not None:
        return calendar_target
    if fallback == FALLBACK_MINIMUM_SOC:
        return fallback_min_soc
    if fallback == FALLBACK_NEGATIVE_PRICE_ONLY:
        return None
    if fallback == FALLBACK_IDLE:
        return None
    return None


def default_boost_target(
    configured: float | None,
    effective_target: float | None,
    car_limit: float | None,
) -> float:
    """Return the boost target SoC."""
    if configured is not None:
        return configured
    if effective_target is not None:
        return effective_target
    if car_limit is not None:
        return car_limit
    return 100.0


def boost_should_stop(
    *,
    connected: bool,
    current_soc: float | None,
    boost_target: float,
    car_limit: float | None,
) -> bool:
    """Return True when boost must turn off automatically."""
    if not connected:
        return True
    if current_soc is None:
        return False
    if current_soc >= boost_target:
        return True
    if car_limit is not None and current_soc >= car_limit:
        return True
    return False


def build_plan(
    *,
    now: datetime,
    current_soc: float | None,
    target_soc: float | None,
    deadline: datetime | None,
    slots: list[PriceSlot],
    battery_kwh: float,
    efficiency: float,
    phases: int,
    voltage: float,
    max_current: float,
    safety_window: timedelta,
    fallback: str = FALLBACK_IDLE,
    negative_price_enabled: bool = False,
    negative_price_cap: float | None = None,
    car_limit: float | None = None,
    taper_start_soc: float = 100.0,
    taper_power_factor: float = 1.0,
) -> PlanResult:
    """Build a charging plan without talking to Home Assistant."""
    power_kw = charging_power_kw(phases, voltage, max_current)
    result = PlanResult(mode=MODE_IDLE, target_soc=target_soc)

    if current_soc is None:
        if deadline is not None and dt_util.as_utc(deadline) - dt_util.as_utc(now) <= safety_window:
            result.mode = MODE_FAILSAFE
            result.charge_now = True
            result.failsafe_reason = FAILSAFE_MISSING_PRICES
        return result

    if target_soc is not None and current_soc >= target_soc:
        result.mode = MODE_TARGET_REACHED
        return result

    price_now = current_price(slots, now)
    cap = negative_price_cap
    if car_limit is not None:
        cap = min(cap, car_limit) if cap is not None else car_limit

    # Fallback: negative price only, no calendar target.
    if target_soc is None and fallback == FALLBACK_NEGATIVE_PRICE_ONLY:
        if price_now is not None and price_now <= 0 and (cap is None or current_soc < cap):
            result.mode = MODE_NEGATIVE_PRICE
            result.charge_now = True
        return result

    if target_soc is None:
        if (
            negative_price_enabled
            and price_now is not None
            and price_now <= 0
            and (cap is None or current_soc < cap)
        ):
            result.mode = MODE_NEGATIVE_PRICE
            result.charge_now = True
        return result

    energy = energy_needed_kwh(target_soc, current_soc, battery_kwh, efficiency)
    duration = tapered_duration_hours(
        current_soc=current_soc,
        target_soc=target_soc,
        battery_kwh=battery_kwh,
        efficiency=efficiency,
        power_kw=power_kw,
        taper_start_soc=taper_start_soc,
        taper_power_factor=taper_power_factor,
    )
    slot_duration = median_slot_duration(slots) if slots else timedelta(hours=1)
    needed = slots_needed(duration, slot_duration)
    result.energy_kwh = energy
    result.duration_hours = duration
    result.slots_needed = needed

    remaining = (
        None
        if deadline is None
        else dt_util.as_utc(deadline) - dt_util.as_utc(now)
    )
    if deadline is not None and remaining is not None and remaining.total_seconds() < duration * 3600:
        result.mode = MODE_FAILSAFE
        result.charge_now = True
        result.failsafe_reason = FAILSAFE_INSUFFICIENT_TIME
        return result

    usable = slots_before_deadline(slots, now, deadline) if deadline else list(slots)
    cover_end = deadline or (now + timedelta(hours=24))
    covers = prices_cover_deadline(slots, now, cover_end) if slots else False
    result.prices_cover_deadline = covers

    if not slots or not usable:
        if deadline is not None and remaining is not None and remaining <= safety_window:
            result.mode = MODE_FAILSAFE
            result.charge_now = True
            result.failsafe_reason = FAILSAFE_MISSING_PRICES
            return result
        # Outside the safety window: wait for prices.
        if (
            negative_price_enabled
            and price_now is not None
            and price_now <= 0
            and (cap is None or current_soc < cap)
        ):
            result.mode = MODE_NEGATIVE_PRICE
            result.charge_now = True
        return result

    if not covers:
        if deadline is not None and remaining is not None and remaining <= safety_window:
            result.mode = MODE_FAILSAFE
            result.charge_now = True
            result.failsafe_reason = FAILSAFE_MISSING_PRICES
            return result
        # Plan against the prices we already know until a wider window arrives.
        chosen = select_cheapest_slots(usable, min(needed, len(usable)))
        result.planned_slots = chosen
        result.estimated_cost = estimate_cost(chosen, power_kw)
        current = next((slot for slot in chosen if slot.start <= now < slot.end), None)
        if current is not None:
            result.mode = MODE_DYNAMIC_PLANNED
            result.charge_now = True
            return result
        if (
            negative_price_enabled
            and price_now is not None
            and price_now <= 0
            and current_soc < (cap if cap is not None else target_soc)
        ):
            result.mode = MODE_NEGATIVE_PRICE
            result.charge_now = True
            return result
        result.mode = MODE_IDLE
        return result

    if needed > len(usable):
        result.mode = MODE_FAILSAFE
        result.charge_now = True
        result.failsafe_reason = FAILSAFE_INSUFFICIENT_TIME
        result.planned_slots = usable
        result.estimated_cost = estimate_cost(usable, power_kw)
        return result

    chosen = select_cheapest_slots(usable, needed)
    result.planned_slots = chosen
    result.estimated_cost = estimate_cost(chosen, power_kw)
    current = next((slot for slot in chosen if slot.start <= now < slot.end), None)
    if current is not None:
        result.mode = MODE_DYNAMIC_PLANNED
        result.charge_now = True
        return result

    if (
        negative_price_enabled
        and price_now is not None
        and price_now <= 0
        and current_soc < (cap if cap is not None else target_soc)
    ):
        result.mode = MODE_NEGATIVE_PRICE
        result.charge_now = True
        return result

    result.mode = MODE_IDLE
    return result


def mark_top_off_plan(plan: PlanResult) -> PlanResult:
    """Label an in-window plan as top-off unless fail-safe already applies."""
    if plan.mode == MODE_FAILSAFE:
        return plan
    if plan.mode in {MODE_DYNAMIC_PLANNED, MODE_IDLE, MODE_NEGATIVE_PRICE}:
        if plan.charge_now and plan.mode == MODE_DYNAMIC_PLANNED:
            plan.mode = MODE_TOP_OFF
        elif not plan.charge_now:
            plan.mode = MODE_TOP_OFF
    return plan


def holding_plan(hold_soc: float) -> PlanResult:
    """Return a paused plan while the car waits at the hold level."""
    return PlanResult(mode=MODE_HOLDING, target_soc=hold_soc, charge_now=False)


def apply_boost_override(plan: PlanResult, boost_active: bool) -> PlanResult:
    """Override a plan when boost charging is active."""
    if not boost_active:
        return plan
    plan.mode = MODE_BOOST
    plan.charge_now = True
    plan.failsafe_reason = None
    return plan
