"""Tests for controlling externally started charging sessions."""

from __future__ import annotations

import pytest
from custom_components.chargeplan.config_flow import charger_schema
from custom_components.chargeplan.const import DOMAIN
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.conftest import BASE_CONFIG, async_setup_base_entities, register_core_services


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ({}, "off"),
        ({"stop_manual_charging": True}, "off"),
        ({"stop_manual_charging": False}, "on"),
    ],
    ids=["default", "enabled", "disabled"],
)
async def test_external_charging_outside_planned_slots(
    hass: HomeAssistant, options: dict, expected: str
) -> None:
    register_core_services(hass, events=[])
    await async_setup_base_entities(hass, plugged="off")
    entry = MockConfigEntry(domain=DOMAIN, title="Car A", data=BASE_CONFIG, options=options)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data

    # The charger starts automatically when the car is plugged in.
    hass.states.async_set("binary_sensor.car_a_plugged", "on")
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.wallbox"}, blocking=True
    )
    assert hass.states.get("switch.wallbox").state == "on"
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert coordinator.data.charging is False
    assert hass.states.get("switch.wallbox").state == expected
    assert coordinator._charger.started_by_us is False

    coordinator.settings.boost_enabled = True
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.data.mode == "boost"
    assert hass.states.get("switch.wallbox").state == "on"


@pytest.mark.parametrize(
    ("defaults", "expected"),
    [
        ({}, True),
        ({"stop_manual_charging": True}, True),
        ({"stop_manual_charging": False}, False),
    ],
)
def test_charger_schema_stop_manual_charging(defaults: dict, expected: bool) -> None:
    schema = charger_schema(defaults)
    key = next(item for item in schema.schema if str(item) == "stop_manual_charging")
    assert key.description == {"suggested_value": expected}
    result = schema({"charger_switch": "switch.wallbox", "stop_manual_charging": expected})
    assert result["stop_manual_charging"] is expected
