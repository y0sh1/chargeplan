"""Tests for car charge-limit handling."""

from __future__ import annotations

from custom_components.ev_charge_planner.charge_limit import (
    evaluate_charge_limit,
    next_valid_step,
)


def test_next_valid_step_respects_step_and_max() -> None:
    assert next_valid_step(95, 50, 100, 10) == 100
    assert next_valid_step(80, 50, 100, 10) == 80
    assert next_valid_step(101, 50, 100, 10) is None


def test_keep_raise_and_cap() -> None:
    keep = evaluate_charge_limit(
        calendar_target=80,
        car_limit=90,
        entity_domain="number",
        auto_raise=True,
        minimum=50,
        maximum=100,
        step=10,
    )
    assert keep.effective_target == 80
    assert keep.raise_to is None
    assert keep.warning is False

    raise_limit = evaluate_charge_limit(
        calendar_target=95,
        car_limit=80,
        entity_domain="number",
        auto_raise=True,
        minimum=50,
        maximum=100,
        step=10,
    )
    assert raise_limit.raise_to == 100
    assert raise_limit.effective_target == 95

    readonly = evaluate_charge_limit(
        calendar_target=95,
        car_limit=80,
        entity_domain="sensor",
        auto_raise=True,
    )
    assert readonly.warning is True
    assert readonly.reason == "read_only"
    assert readonly.effective_target == 80

    disabled = evaluate_charge_limit(
        calendar_target=95,
        car_limit=80,
        entity_domain="number",
        auto_raise=False,
    )
    assert disabled.reason == "auto_raise_disabled"

    failed = evaluate_charge_limit(
        calendar_target=95,
        car_limit=80,
        entity_domain="number",
        auto_raise=True,
        service_failed=True,
    )
    assert failed.reason == "service_failed"
    assert failed.effective_target == 80
