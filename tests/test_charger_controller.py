"""Tests for charger control and shared charger coordination."""

from __future__ import annotations

from custom_components.ev_charge_planner.charger_controller import (
    ChargerController,
    claim_charger,
    has_conflict,
    owns_charger,
    release_charger,
)
from homeassistant.core import HomeAssistant

from tests.conftest import register_core_services


async def test_claim_release_and_conflict(hass: HomeAssistant) -> None:
    claim_charger(hass, "switch.wallbox", "entry-a")
    assert owns_charger(hass, "switch.wallbox", "entry-a")
    claim_charger(hass, "switch.wallbox", "entry-b")
    assert has_conflict(hass, "switch.wallbox")
    assert not owns_charger(hass, "switch.wallbox", "entry-a")
    release_charger(hass, "switch.wallbox", "entry-b")
    assert not has_conflict(hass, "switch.wallbox")
    assert owns_charger(hass, "switch.wallbox", "entry-a")


async def test_passive_entries_send_no_commands(hass: HomeAssistant) -> None:
    from tests.conftest import async_add_fake_entities

    calls = register_core_services(hass)
    await async_add_fake_entities(hass, charger_on=True)
    controller = ChargerController(
        hass, {"charger_switch": "switch.wallbox"}, "entry-a"
    )
    await controller.async_apply(
        should_charge=False,
        current_a=None,
        phases=None,
        stop_manual=True,
        allow_commands=False,
    )
    assert calls["switch_off"] == []
    assert hass.states.get("switch.wallbox").state == "on"


async def test_controller_starts_and_stops_own_charging(hass: HomeAssistant) -> None:
    from tests.conftest import async_add_fake_entities

    register_core_services(hass)
    await async_add_fake_entities(hass, charger_on=False)
    controller = ChargerController(
        hass,
        {
            "charger_switch": "switch.wallbox",
            "charger_current_entity": "number.wallbox_current",
        },
        "entry-a",
    )
    await controller.async_apply(
        should_charge=True,
        current_a=12,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    assert hass.states.get("switch.wallbox").state == "on"
    assert controller.started_by_us is True
    await controller.async_apply(
        should_charge=False,
        current_a=None,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    assert hass.states.get("switch.wallbox").state == "off"
    assert float(hass.states.get("number.wallbox_current").state) == 12.0
