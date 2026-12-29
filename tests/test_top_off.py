"""Tests for delayed top-off battery care."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from custom_components.chargeplan.planner import build_plan, resolve_top_off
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
        "buffer": timedelta(minutes=30),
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
