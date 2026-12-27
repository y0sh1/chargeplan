"""Tests for the pure planner, boost, and fail-safe."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from custom_components.ev_charge_planner.planner import (
    apply_boost_override,
    boost_should_stop,
    build_plan,
    duration_hours,
    energy_needed_kwh,
    select_cheapest_slots,
    slots_needed,
)
from custom_components.ev_charge_planner.price_adapters.base import PriceSlot

TZ = UTC
NOW = datetime(2026, 6, 1, 10, 0, tzinfo=TZ)


def _slots(prices: list[float], start: datetime = NOW) -> list[PriceSlot]:
    result = []
    for index, price in enumerate(prices):
        slot_start = start + timedelta(hours=index)
        result.append(
            PriceSlot(slot_start, slot_start + timedelta(hours=1), price)
        )
    return result


def test_energy_duration_and_slot_rounding() -> None:
    energy = energy_needed_kwh(80, 40, 60, 0.9)
    assert round(energy, 4) == round(24 / 0.9, 4)
    hours = duration_hours(energy, 11.04)
    assert hours > 0
    assert slots_needed(1.1, timedelta(hours=1)) == 2
    assert slots_needed(2.0, timedelta(hours=1)) == 2


def test_cheapest_non_contiguous_slots_before_deadline() -> None:
    slots = _slots([0.40, 0.10, 0.30, 0.05, 0.50])
    chosen = select_cheapest_slots(slots[:4], 2)
    assert [slot.price_eur_per_kwh for slot in chosen] == [0.10, 0.05]


def test_plan_selects_cheapest_and_charges_in_slot() -> None:
    slots = _slots([0.40, 0.10, 0.30, 0.05, 0.50, 0.20, 0.22, 0.18])
    plan = build_plan(
        now=NOW,
        current_soc=70,
        target_soc=80,
        deadline=NOW + timedelta(hours=6),
        slots=slots,
        battery_kwh=10,
        efficiency=1.0,
        phases=1,
        voltage=230,
        max_current=16,
        safety_window=timedelta(hours=6),
    )
    assert plan.slots_needed >= 1
    assert plan.planned_slots
    assert plan.planned_slots[0].price_eur_per_kwh <= 0.40


def test_negative_price_charging() -> None:
    slots = _slots([-0.02, 0.20, 0.30])
    plan = build_plan(
        now=NOW,
        current_soc=50,
        target_soc=None,
        deadline=None,
        slots=slots,
        battery_kwh=60,
        efficiency=0.9,
        phases=3,
        voltage=230,
        max_current=16,
        safety_window=timedelta(hours=6),
        fallback="negative_price_only",
    )
    assert plan.mode == "negative_price"
    assert plan.charge_now is True


def test_boost_override_and_auto_stop() -> None:
    plan = build_plan(
        now=NOW,
        current_soc=40,
        target_soc=80,
        deadline=NOW + timedelta(hours=10),
        slots=_slots([0.2] * 10),
        battery_kwh=60,
        efficiency=0.9,
        phases=3,
        voltage=230,
        max_current=16,
        safety_window=timedelta(hours=6),
    )
    boosted = apply_boost_override(plan, True)
    assert boosted.mode == "boost"
    assert boosted.charge_now is True
    assert boost_should_stop(
        connected=False, current_soc=40, boost_target=80, car_limit=90
    )
    assert boost_should_stop(
        connected=True, current_soc=80, boost_target=80, car_limit=90
    )


def test_failsafe_insufficient_time_and_missing_prices() -> None:
    tight = build_plan(
        now=NOW,
        current_soc=20,
        target_soc=90,
        deadline=NOW + timedelta(minutes=30),
        slots=_slots([0.2] * 4),
        battery_kwh=60,
        efficiency=0.9,
        phases=3,
        voltage=230,
        max_current=16,
        safety_window=timedelta(hours=6),
    )
    assert tight.mode == "failsafe"
    assert tight.failsafe_reason == "insufficient_time"

    missing_inside = build_plan(
        now=NOW,
        current_soc=40,
        target_soc=80,
        deadline=NOW + timedelta(hours=3),
        slots=[],
        battery_kwh=20,
        efficiency=1.0,
        phases=3,
        voltage=230,
        max_current=16,
        safety_window=timedelta(hours=6),
    )
    assert missing_inside.mode == "failsafe"
    assert missing_inside.failsafe_reason == "missing_prices"

    missing_outside = build_plan(
        now=NOW,
        current_soc=70,
        target_soc=80,
        deadline=NOW + timedelta(hours=20),
        slots=[],
        battery_kwh=10,
        efficiency=1.0,
        phases=3,
        voltage=230,
        max_current=16,
        safety_window=timedelta(hours=6),
    )
    assert missing_outside.mode != "failsafe"
    assert missing_outside.charge_now is False
    assert missing_outside.planned_slots == []


def _partial_plan_kwargs(**overrides):
    values = {
        "now": NOW,
        "current_soc": 70,
        "target_soc": 80,
        "deadline": NOW + timedelta(days=5),
        "slots": _slots([0.05, 0.40, 0.30, 0.10, 0.50, 0.20, 0.22, 0.18]),
        "battery_kwh": 10,
        "efficiency": 1.0,
        "phases": 1,
        "voltage": 230,
        "max_current": 16,
        "safety_window": timedelta(hours=6),
    }
    values.update(overrides)
    return values


def test_partial_prices_plan_cheapest_known_slots_and_charge_now() -> None:
    plan = build_plan(**_partial_plan_kwargs())
    assert plan.prices_cover_deadline is False
    assert plan.planned_slots
    assert plan.estimated_cost is not None
    assert plan.slots_needed >= 1
    assert len(plan.planned_slots) == min(plan.slots_needed, 8)
    assert plan.planned_slots[0].price_eur_per_kwh == 0.05
    assert plan.mode == "dynamic_planned"
    assert plan.charge_now is True
    assert plan.failsafe_reason is None


def test_partial_prices_plan_waits_for_later_cheap_slot() -> None:
    plan = build_plan(
        **_partial_plan_kwargs(slots=_slots([0.50, 0.40, 0.30, 0.05, 0.45, 0.42, 0.41, 0.39]))
    )
    assert plan.prices_cover_deadline is False
    assert plan.planned_slots
    assert all(slot.start > NOW for slot in plan.planned_slots)
    assert min(slot.price_eur_per_kwh for slot in plan.planned_slots) == 0.05
    assert plan.mode == "idle"
    assert plan.charge_now is False
    assert plan.failsafe_reason is None


def test_partial_prices_inside_safety_window_still_failsafe() -> None:
    plan = build_plan(
        **_partial_plan_kwargs(
            current_soc=40,
            deadline=NOW + timedelta(hours=3),
            slots=_slots([0.20, 0.10]),
            battery_kwh=20,
        )
    )
    assert plan.prices_cover_deadline is False
    assert plan.mode == "failsafe"
    assert plan.failsafe_reason == "missing_prices"
    assert plan.charge_now is True


def test_partial_prices_use_all_known_slots_when_more_are_needed() -> None:
    plan = build_plan(
        **_partial_plan_kwargs(
            current_soc=20,
            target_soc=90,
            slots=_slots([0.40, 0.10, 0.30, 0.05]),
            battery_kwh=60,
            efficiency=0.9,
            phases=3,
            voltage=230,
            max_current=16,
        )
    )
    assert plan.prices_cover_deadline is False
    assert plan.slots_needed > len(plan.planned_slots)
    assert len(plan.planned_slots) == 4
    assert plan.mode == "dynamic_planned"
    assert plan.charge_now is True
    assert plan.failsafe_reason is None


def test_full_coverage_remaining_shorter_than_duration_still_failsafe() -> None:
    plan = build_plan(
        now=NOW,
        current_soc=20,
        target_soc=90,
        deadline=NOW + timedelta(hours=4),
        slots=_slots([0.20, 0.10, 0.30, 0.40]),
        battery_kwh=60,
        efficiency=0.9,
        phases=3,
        voltage=230,
        max_current=16,
        safety_window=timedelta(hours=6),
    )
    assert plan.mode == "failsafe"
    assert plan.failsafe_reason == "insufficient_time"
    assert plan.charge_now is True
