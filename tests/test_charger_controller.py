"""Tests for charger control and shared charger coordination."""

from __future__ import annotations

from custom_components.chargeplan.charger_controller import (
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


async def test_unchanged_current_is_not_written_again(hass: HomeAssistant) -> None:
    from tests.conftest import async_add_fake_entities

    register_core_services(hass)
    await async_add_fake_entities(hass, charger_on=True)
    writes: list[float] = []

    async def _capture(event) -> None:
        if event.data.get("domain") == "number" and event.data.get("service") == "set_value":
            writes.append(float(event.data["service_data"]["value"]))

    hass.bus.async_listen("call_service", _capture)
    controller = ChargerController(
        hass,
        {
            "charger_switch": "switch.wallbox",
            "charger_current_entity": "number.wallbox_current",
        },
        "entry-a",
    )
    hass.states.async_set(
        "number.wallbox_current", "12", {"min": 6, "max": 16, "step": 1}
    )
    await controller.async_apply(
        should_charge=True,
        current_a=12,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    await hass.async_block_till_done()
    assert writes == []
    await controller.async_apply(
        should_charge=True,
        current_a=10,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    await hass.async_block_till_done()
    assert writes == [10.0]


async def test_charger_ownership_survives_restart(hass: HomeAssistant) -> None:
    from tests.conftest import async_add_fake_entities

    register_core_services(hass)
    await async_add_fake_entities(hass, charger_on=False)
    first = ChargerController(
        hass, {"charger_switch": "switch.wallbox"}, "entry-a"
    )
    await first.async_load()
    await first.async_apply(
        should_charge=True,
        current_a=None,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    assert first.started_by_us is True
    assert hass.states.get("switch.wallbox").state == "on"

    restored = ChargerController(
        hass, {"charger_switch": "switch.wallbox"}, "entry-a"
    )
    await restored.async_load()
    assert restored.started_by_us is True
    await restored.async_apply(
        should_charge=False,
        current_a=None,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    assert hass.states.get("switch.wallbox").state == "off"
