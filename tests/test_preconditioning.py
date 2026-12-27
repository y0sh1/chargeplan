"""Tests for preconditioning window and entity handling."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from custom_components.ev_charge_planner.preconditioning import (
    PreconditioningController,
    compute_window,
    should_precondition,
)
from homeassistant.core import HomeAssistant

NOW = datetime(2026, 6, 2, 7, 45, tzinfo=UTC)
DEADLINE = datetime(2026, 6, 2, 8, 0, tzinfo=UTC)


def test_window_uses_event_end_time() -> None:
    window = compute_window(DEADLINE, timedelta(minutes=20), NOW)
    assert window.active is True
    assert window.start == DEADLINE - timedelta(minutes=20)
    assert window.end == DEADLINE
    inactive = compute_window(DEADLINE, timedelta(minutes=20), DEADLINE)
    assert inactive.active is False


def test_opt_in_and_keyword() -> None:
    assert (
        should_precondition(
            enabled=False,
            window_active=True,
            keyword_configured=False,
            keyword_match=True,
            at_home=True,
            connected=True,
            owns_charger=True,
        )
        is False
    )
    assert (
        should_precondition(
            enabled=True,
            window_active=True,
            keyword_configured=True,
            keyword_match=False,
            at_home=True,
            connected=True,
            owns_charger=True,
        )
        is False
    )
    assert (
        should_precondition(
            enabled=True,
            window_active=True,
            keyword_configured=True,
            keyword_match=True,
            at_home=True,
            connected=True,
            owns_charger=True,
        )
        is True
    )


async def test_switch_climate_and_button(hass: HomeAssistant) -> None:
    from tests.conftest import async_add_fake_entities

    button_calls: list[str] = []
    await async_add_fake_entities(
        hass,
        extra_switches=["switch.precondition"],
        climates=["climate.car"],
        buttons=["button.precondition"],
        button_calls=button_calls,
    )
    controller = PreconditioningController()
    await controller.async_start(hass, "switch.precondition", DEADLINE)
    await controller.async_start(hass, "climate.car", DEADLINE)
    await controller.async_start(hass, "button.precondition", DEADLINE)
    await controller.async_start(hass, "button.precondition", DEADLINE)
    await hass.async_block_till_done()
    assert hass.states.get("switch.precondition").state == "on"
    assert hass.states.get("climate.car").state == "heat"
    assert button_calls == ["button.precondition"]
    await controller.async_stop(hass, "switch.precondition")
    controller.started_by_us = True
    await controller.async_stop(hass, "climate.car")
    await hass.async_block_till_done()
    assert hass.states.get("switch.precondition").state == "off"
    assert hass.states.get("climate.car").state == "off"
