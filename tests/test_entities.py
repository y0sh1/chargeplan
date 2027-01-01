"""Entity and diagnostics tests."""

from __future__ import annotations

from custom_components.chargeplan.const import DOMAIN
from custom_components.chargeplan.diagnostics import (
    async_get_config_entry_diagnostics,
)
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.conftest import BASE_CONFIG, async_setup_base_entities, register_core_services


async def test_entities_created_and_diagnostics(hass: HomeAssistant) -> None:
    register_core_services(hass, events=[])
    await async_setup_base_entities(hass)
    entry = MockConfigEntry(domain=DOMAIN, title="Car A", data=BASE_CONFIG)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    expected = [
        "switch.car_a_planner_enabled",
        "switch.car_a_solar_surplus_enabled",
        "switch.car_a_negative_price_charging_enabled",
        "switch.car_a_auto_raise_car_charge_limit_enabled",
        "switch.car_a_preconditioning_enabled",
        "switch.car_a_delayed_top_off_enabled",
        "switch.car_a_boost_charge_now",
        "sensor.car_a_charging_mode",
        "sensor.car_a_next_departure_deadline",
        "sensor.car_a_target_soc",
        "sensor.car_a_planned_schedule",
        "sensor.car_a_estimated_session_cost",
        "sensor.car_a_available_solar_surplus",
        "binary_sensor.car_a_charge_limit_warning",
        "binary_sensor.car_a_car_home_and_plugged_in",
        "binary_sensor.car_a_schedule_warning",
        "number.car_a_fallback_minimum_soc",
        "number.car_a_max_charging_current",
        "number.car_a_boost_target_soc",
        "button.car_a_recalculate_schedule_now",
    ]
    for entity_id in expected:
        assert hass.states.get(entity_id) is not None, entity_id

    surplus = hass.states.get("sensor.car_a_available_solar_surplus")
    assert surplus is not None
    assert float(surplus.state) == 0.0
    cost = hass.states.get("sensor.car_a_estimated_session_cost")
    assert cost is not None
    assert cost.attributes.get("state_class") == "total"
    assert cost.attributes.get("device_class") == "monetary"

    hass.states.async_set("sensor.car_a_soc", "unavailable", {"unit_of_measurement": "%"})
    coordinator = entry.runtime_data
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.car_a_charging_mode").state == "unavailable"
    assert hass.states.get("binary_sensor.car_a_car_home_and_plugged_in").state == "unavailable"
    assert coordinator.last_update_success is True
    assert hass.states.get("switch.car_a_planner_enabled").state != "unavailable"

    hass.states.async_set("sensor.car_a_soc", "40", {"unit_of_measurement": "%"})
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.last_update_success is True
    assert hass.states.get("sensor.car_a_charging_mode").state != "unavailable"

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["entry"]["data"]["car_name"] == "**REDACTED**"
    assert diagnostics["entry"]["title"] == "**REDACTED**"
    assert "planner" in diagnostics
    assert diagnostics["planner"]["mode"] in {
        "idle",
        "away",
        "unplugged",
        "dynamic_planned",
        "target_reached",
        "failsafe",
    }
