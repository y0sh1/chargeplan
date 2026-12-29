"""Tests for delayed top-off battery care."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from custom_components.chargeplan.planner import (
    build_plan,
    charging_power_kw,
    duration_hours,
    energy_needed_kwh,
    resolve_top_off,
    tapered_duration_hours,
)
from custom_components.chargeplan.price_adapters.base import PriceSlot

TZ = UTC
NOW = datetime(2026, 6, 1, 10, 0, tzinfo=TZ)


def _slots(prices: list[float], start: datetime = NOW) -> list[PriceSlot]:
    result = []
    for index, price in enumerate(prices):
        slot_start = start + timedelta(hours=index)
        result.append(PriceSlot(slot_start, slot_start + timedelta(hours=1), price))
    return result


def _resolve(**overrides):
    values = {
        "enabled": True,
        "hold_soc": 80,
        "current_soc": 50,
        "target_soc": 100,
        "deadline": NOW + timedelta(hours=10),
        "now": NOW,
        "battery_kwh": 60,
        "efficiency": 0.9,
        "phases": 3,
        "voltage": 230,
        "max_current": 16,
        "ready_before": timedelta(minutes=30),
        "min_lead": timedelta(minutes=45),
        "precondition_lead": None,
    }
    values.update(overrides)
    return resolve_top_off(**values)


def test_top_off_inactive_when_disabled_or_target_not_above_hold() -> None:
    disabled = _resolve(enabled=False)
    assert disabled.active is False
    assert disabled.planning_target == 100
    equal = _resolve(target_soc=80)
    assert equal.active is False
    below = _resolve(target_soc=70)
    assert below.active is False


def test_top_off_window_uses_remaining_energy_buffer_and_min_lead() -> None:
    state = _resolve(current_soc=80)
    assert state.active is True
    assert state.phase == "holding"
    assert state.start is not None
    assert state.start < NOW + timedelta(hours=10)
    # 20% of 60 kWh / 0.9 at ~11 kW is a bit over an hour, plus buffer/min lead.
    assert NOW + timedelta(hours=10) - state.start >= timedelta(minutes=45)


def test_holding_after_hold_until_window() -> None:
    state = _resolve(current_soc=80, deadline=NOW + timedelta(hours=8))
    assert state.phase == "holding"
    assert state.planning_target == 80


def test_top_off_phase_plans_to_full_target() -> None:
    deadline = NOW + timedelta(hours=2)
    state = _resolve(current_soc=80, target_soc=100, deadline=deadline, min_lead=timedelta(hours=3))
    assert state.phase == "top_off"
    assert state.planning_target == 100
    plan = build_plan(
        now=NOW,
        current_soc=80,
        target_soc=state.planning_target,
        deadline=deadline,
        slots=_slots([0.40, 0.10, 0.30, 0.05]),
        battery_kwh=10,
        efficiency=1.0,
        phases=1,
        voltage=230,
        max_current=16,
        safety_window=timedelta(hours=6),
    )
    assert plan.planned_slots
    assert min(slot.price_eur_per_kwh for slot in plan.planned_slots) <= 0.40


def test_top_off_start_is_deadline_minus_ready_before_minus_tapered_time() -> None:
    deadline = NOW + timedelta(hours=10)
    ready_before = timedelta(minutes=30)
    state = _resolve(
        current_soc=80,
        deadline=deadline,
        ready_before=ready_before,
        min_lead=timedelta(minutes=0),
        taper_start_soc=90,
        taper_power_factor=0.5,
    )
    duration = timedelta(
        hours=tapered_duration_hours(
            current_soc=80,
            target_soc=100,
            battery_kwh=60,
            efficiency=0.9,
            power_kw=charging_power_kw(3, 230, 16),
            taper_start_soc=90,
            taper_power_factor=0.5,
        )
    )
    assert state.start == deadline - ready_before - duration


def test_taper_makes_top_off_start_earlier_than_full_power() -> None:
    power = charging_power_kw(3, 230, 16)
    full = duration_hours(energy_needed_kwh(100, 80, 60, 0.9), power)
    tapered = tapered_duration_hours(
        current_soc=80,
        target_soc=100,
        battery_kwh=60,
        efficiency=0.9,
        power_kw=power,
        taper_start_soc=90,
        taper_power_factor=0.5,
    )
    assert tapered > full
    without = _resolve(current_soc=80, taper_start_soc=100, taper_power_factor=1.0)
    with_taper = _resolve(current_soc=80, taper_start_soc=90, taper_power_factor=0.5)
    assert with_taper.start is not None and without.start is not None
    assert with_taper.start < without.start


def test_failsafe_uses_taper_when_full_power_would_still_fit() -> None:
    # 90% -> 100% of 60 kWh at ~11 kW is about 0.6 h at full power, but ~1.2 h with 0.5 taper.
    plan = build_plan(
        now=NOW,
        current_soc=90,
        target_soc=100,
        deadline=NOW + timedelta(minutes=50),
        slots=_slots([0.2] * 4),
        battery_kwh=60,
        efficiency=0.9,
        phases=3,
        voltage=230,
        max_current=16,
        safety_window=timedelta(hours=6),
        taper_start_soc=90,
        taper_power_factor=0.5,
    )
    assert plan.mode == "failsafe"
    assert plan.failsafe_reason == "insufficient_time"


def test_full_target_failsafe_still_applies_before_hold_split() -> None:
    plan = build_plan(
        now=NOW,
        current_soc=50,
        target_soc=100,
        deadline=NOW + timedelta(minutes=40),
        slots=_slots([0.2] * 4),
        battery_kwh=60,
        efficiency=0.9,
        phases=3,
        voltage=230,
        max_current=16,
        safety_window=timedelta(hours=6),
    )
    assert plan.mode == "failsafe"
    assert plan.failsafe_reason == "insufficient_time"
