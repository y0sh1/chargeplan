"""Tests for preconditioning window and entity handling."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from custom_components.chargeplan.preconditioning import (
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
    switch = PreconditioningController()
    climate = PreconditioningController()
    button = PreconditioningController()
    await switch.async_start(hass, "switch.precondition", DEADLINE)
    await climate.async_start(hass, "climate.car", DEADLINE)
    await button.async_start(hass, "button.precondition", DEADLINE)
    await button.async_start(hass, "button.precondition", DEADLINE)
    await hass.async_block_till_done()
    assert hass.states.get("switch.precondition").state == "on"
    assert hass.states.get("climate.car").state == "heat"
    assert button_calls == ["button.precondition"]
    await switch.async_stop(hass, "switch.precondition")
    await climate.async_stop(hass, "climate.car")
    await hass.async_block_till_done()
    assert hass.states.get("switch.precondition").state == "off"
    assert hass.states.get("climate.car").state == "off"


async def test_climate_turn_on_once_and_respects_existing_state(hass: HomeAssistant) -> None:
    from tests.conftest import async_add_fake_entities

    await async_add_fake_entities(hass, climates=["climate.car"])
    hass.states.async_set("climate.car", "heat")
    controller = PreconditioningController()
    await controller.async_start(hass, "climate.car", DEADLINE)
    await controller.async_start(hass, "climate.car", DEADLINE)
    assert controller.started_by_us is False
    await controller.async_stop(hass, "climate.car")
    assert hass.states.get("climate.car").state == "heat"


async def test_climate_unsupported_mode_does_not_raise(hass: HomeAssistant) -> None:
    from homeassistant.components.climate.const import HVACMode

    from tests.conftest import FakeClimate, _async_component

    climate_component = await _async_component(hass, "climate")
    entity = FakeClimate("climate.cool_only")
    entity._attr_hvac_modes = [HVACMode.OFF, HVACMode.COOL]
    await climate_component.async_add_entities([entity])
    await hass.async_block_till_done()
    controller = PreconditioningController()
    await controller.async_start(hass, "climate.cool_only", DEADLINE, "heat")
    await hass.async_block_till_done()
    assert hass.states.get("climate.cool_only").state in {"cool", "heat", "on"}


async def test_switch_already_on_is_not_turned_off(hass: HomeAssistant) -> None:
    from tests.conftest import async_add_fake_entities

    await async_add_fake_entities(hass, extra_switches=["switch.precondition"])
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.precondition"}, blocking=True
    )
    controller = PreconditioningController()
    await controller.async_start(hass, "switch.precondition", DEADLINE)
    assert controller.started_by_us is False
    await controller.async_stop(hass, "switch.precondition")
    assert hass.states.get("switch.precondition").state == "on"


async def test_moved_window_keeps_ownership_of_switch_we_started(
    hass: HomeAssistant,
) -> None:
    from tests.conftest import async_add_fake_entities

    await async_add_fake_entities(hass, extra_switches=["switch.precondition"])
    controller = PreconditioningController()
    await controller.async_start(hass, "switch.precondition", DEADLINE)
    await hass.async_block_till_done()
    assert controller.started_by_us is True
    await controller.async_start(
        hass, "switch.precondition", DEADLINE + timedelta(minutes=20)
    )
    assert controller.started_by_us is True
    await controller.async_stop(hass, "switch.precondition")
    await hass.async_block_till_done()
    assert hass.states.get("switch.precondition").state == "off"


async def test_moved_window_keeps_ownership_of_climate_we_started(
    hass: HomeAssistant,
) -> None:
    from tests.conftest import async_add_fake_entities

    await async_add_fake_entities(hass, climates=["climate.car"])
    controller = PreconditioningController()
    await controller.async_start(hass, "climate.car", DEADLINE)
    await hass.async_block_till_done()
    assert hass.states.get("climate.car").state == "heat"
    assert controller.started_by_us is True

    moved = DEADLINE + timedelta(minutes=30)
    await controller.async_start(hass, "climate.car", moved)
    assert controller.started_by_us is True
    await controller.async_stop(hass, "climate.car")
    await hass.async_block_till_done()
    assert hass.states.get("climate.car").state == "off"


async def test_restart_keeps_ownership_of_climate_we_started(hass: HomeAssistant) -> None:
    from tests.conftest import async_add_fake_entities

    await async_add_fake_entities(hass, climates=["climate.car"])
    first = PreconditioningController(hass, "entry-a")
    await first.async_load()
    await first.async_start(hass, "climate.car", DEADLINE)
    await hass.async_block_till_done()
    assert first.started_by_us is True

    restored = PreconditioningController(hass, "entry-a")
    await restored.async_load()
    assert restored.started_by_us is True
    await restored.async_start(hass, "climate.car", DEADLINE + timedelta(minutes=15))
    assert restored.started_by_us is True
    await restored.async_stop(hass, "climate.car")
    await hass.async_block_till_done()
    assert hass.states.get("climate.car").state == "off"


async def test_changing_entity_stops_the_one_chargeplan_started(
    hass: HomeAssistant,
) -> None:
    from tests.conftest import async_add_fake_entities

    await async_add_fake_entities(
        hass, extra_switches=["switch.old_cabin", "switch.new_cabin"]
    )
    controller = PreconditioningController()
    await controller.async_start(hass, "switch.old_cabin", DEADLINE)
    await hass.async_block_till_done()
    assert hass.states.get("switch.old_cabin").state == "on"
    await controller.async_start(hass, "switch.new_cabin", DEADLINE)
    await hass.async_block_till_done()
    assert hass.states.get("switch.old_cabin").state == "off"
    assert hass.states.get("switch.new_cabin").state == "on"
    assert controller.started_entity == "switch.new_cabin"
