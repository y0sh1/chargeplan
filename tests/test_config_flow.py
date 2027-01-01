"""Tests for the config flow and options flow."""

from __future__ import annotations

from custom_components.chargeplan.const import DOMAIN
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.conftest import BASE_CONFIG, async_setup_base_entities, register_core_services


async def _complete_flow(hass: HomeAssistant, overrides: dict | None = None) -> dict:
    data = {**BASE_CONFIG, **(overrides or {})}
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] == FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "car_name": data["car_name"],
            "soc_sensor": data["soc_sensor"],
            "battery_capacity_kwh": data["battery_capacity_kwh"],
            "location_entity": data["location_entity"],
            "home_zone": data["home_zone"],
            "connection_sensor": data["connection_sensor"],
            "connected_states": "connected,charging",
        },
    )
    assert result["step_id"] == "charger"
    if result["type"] != FlowResultType.FORM:
        return result
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "charger_switch": data["charger_switch"],
            "charger_power_sensor": data["charger_power_sensor"],
            "charger_current_entity": data["charger_current_entity"],
            "phases": 3,
            "voltage": 230,
            "charging_efficiency": 0.9,
            "phase_1_value": "1",
            "phase_3_value": "3",
            "stop_manual_charging": False,
        },
    )
    if result["type"] != FlowResultType.FORM:
        return result
    assert result["step_id"] == "prices"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "price_sensor": data["price_sensor"],
            "price_adapter": "zonneplan",
            "generic_attribute": "forecast",
            "generic_start_field": "start",
            "generic_end_field": "end",
            "generic_price_field": "price",
            "generic_price_multiplier": 1.0,
            "negative_price_cap_soc": 100,
            "failsafe_safety_window_hours": 6,
            "boost_target_soc": "",
        },
    )
    assert result["step_id"] == "calendar"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "calendar_entity": data["calendar_entity"],
            "calendar_keyword": data.get("calendar_keyword", ""),
            "lookahead_days": 7,
            "all_day_deadline_time": "08:00:00",
            "fallback_behavior": "idle",
            "fallback_min_soc": 50,
            "calendar_refresh_minutes": 15,
        },
    )
    assert result["step_id"] == "solar"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "p1_net_power_sensor": data["p1_net_power_sensor"],
            "solar_start_threshold_w": 1400,
            "solar_stop_threshold_w": 1200,
            "solar_min_on_seconds": 60,
            "solar_min_off_seconds": 60,
            "solar_smoothing_samples": 3,
            "phase_switch_cooldown_seconds": 300,
        },
    )
    assert result["step_id"] == "preconditioning"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "precondition_lead_minutes": 20,
            "precondition_keyword": "",
        },
    )
    assert result["step_id"] == "top_off"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "top_off_hold_soc": 80,
            "top_off_ready_before_minutes": 30,
            "top_off_min_lead_minutes": 45,
        },
    )
    return result


async def test_full_config_flow(hass: HomeAssistant) -> None:
    register_core_services(hass)
    await async_setup_base_entities(hass)
    result = await _complete_flow(hass)
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["title"] == "Car A"
    assert result["data"]["soc_sensor"] == "sensor.car_a_soc"


async def test_two_cars_and_duplicate_rejected(hass: HomeAssistant) -> None:
    register_core_services(hass)
    await async_setup_base_entities(hass)
    first = await _complete_flow(hass)
    assert first["type"] == FlowResultType.CREATE_ENTRY

    second = await _complete_flow(
        hass,
        {
            "car_name": "Car B",
            "soc_sensor": "sensor.car_b_soc",
            "location_entity": "device_tracker.car_b",
            "connection_sensor": "binary_sensor.car_b_plugged",
            "calendar_keyword": "Car B",
        },
    )
    assert second["type"] == FlowResultType.CREATE_ENTRY, second

    duplicate = await _complete_flow(hass)
    assert duplicate["type"] == FlowResultType.ABORT
    assert duplicate["reason"] == "already_configured"


async def test_invalid_domain_rejected(hass: HomeAssistant) -> None:
    register_core_services(hass)
    await async_setup_base_entities(hass)
    hass.states.async_set("switch.not_a_sensor", "on")
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    try:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "car_name": "Car A",
                "soc_sensor": "switch.not_a_sensor",
                "battery_capacity_kwh": 60,
                "location_entity": "device_tracker.car_a",
                "home_zone": "zone.home",
            },
        )
    except InvalidData:
        return
    assert result["type"] == FlowResultType.FORM
    assert result["errors"]["soc_sensor"] == "invalid_domain"


async def test_options_flow_updates_settings(hass: HomeAssistant) -> None:
    register_core_services(hass)
    await async_setup_base_entities(hass)
    entry = MockConfigEntry(domain=DOMAIN, title="Car A", data=BASE_CONFIG)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == FlowResultType.MENU
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "calendar"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "calendar_entity": "calendar.ev",
            "calendar_keyword": "EV",
            "lookahead_days": 5,
            "all_day_deadline_time": "07:30:00",
            "fallback_behavior": "minimum_soc",
            "fallback_min_soc": 40,
            "calendar_refresh_minutes": 10,
        },
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options["lookahead_days"] == 5
    assert entry.options["calendar_keyword"] == "EV"

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "user"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "car_name": "Car A",
            "soc_sensor": "sensor.car_a_soc",
            "battery_capacity_kwh": 60,
            "location_entity": "device_tracker.car_a",
            "home_zone": "zone.home",
            "connection_sensor": "",
            "connected_states": "connected,charging,waiting",
            "car_charge_limit_entity": "",
            "car_charge_timer_entity": "",
        },
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options.get("connection_sensor") in ("", None)
    assert entry.unique_id == "sensor.car_a_soc|switch.wallbox"


async def _reconfigure(hass: HomeAssistant, entry, overrides: dict | None = None) -> dict:
    data = {**BASE_CONFIG, **entry.options, **(overrides or {})}
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "entry_id": entry.entry_id,
        },
    )
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "car_name": data["car_name"],
            "soc_sensor": data["soc_sensor"],
            "battery_capacity_kwh": data["battery_capacity_kwh"],
            "location_entity": data["location_entity"],
            "home_zone": data["home_zone"],
            "connection_sensor": data.get("connection_sensor", ""),
            "connected_states": data.get("connected_states", "connected,charging,waiting"),
        },
    )
    if result["type"] == FlowResultType.ABORT:
        return result
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "charger_switch": data["charger_switch"],
            "charger_power_sensor": data.get("charger_power_sensor", ""),
            "charger_current_entity": data.get("charger_current_entity", ""),
            "phases": 3,
            "voltage": 230,
            "charging_efficiency": 0.9,
            "phase_1_value": "1",
            "phase_3_value": "3",
            "stop_manual_charging": True,
        },
    )
    if result["type"] == FlowResultType.ABORT:
        return result
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "price_sensor": data["price_sensor"],
            "price_adapter": "zonneplan",
            "generic_attribute": "forecast",
            "generic_start_field": "start",
            "generic_end_field": "end",
            "generic_price_field": "price",
            "generic_price_multiplier": 1.0,
            "negative_price_cap_soc": 100,
            "failsafe_safety_window_hours": 6,
        },
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "calendar_entity": data["calendar_entity"],
            "calendar_keyword": data.get("calendar_keyword", ""),
            "lookahead_days": 7,
            "all_day_deadline_time": "08:00:00",
            "fallback_behavior": "idle",
            "fallback_min_soc": 50,
            "calendar_refresh_minutes": 15,
        },
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "p1_net_power_sensor": data.get("p1_net_power_sensor", ""),
            "solar_start_threshold_w": 1400,
            "solar_stop_threshold_w": 1200,
            "solar_min_on_seconds": 60,
            "solar_min_off_seconds": 60,
            "solar_smoothing_samples": 3,
            "phase_switch_cooldown_seconds": 300,
        },
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"precondition_lead_minutes": 20, "precondition_keyword": ""},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "top_off_hold_soc": 80,
            "top_off_ready_before_minutes": 30,
            "top_off_min_lead_minutes": 45,
            "top_off_taper_start_soc": 90,
            "top_off_taper_power_factor": 0.5,
        },
    )
    return result


async def test_reconfigure_updates_entry_and_unique_id(hass: HomeAssistant) -> None:
    register_core_services(hass)
    await async_setup_base_entities(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Car A",
        data=BASE_CONFIG,
        unique_id="sensor.car_a_soc|switch.wallbox",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    hass.states.async_set("sensor.car_b_soc", "55", {"unit_of_measurement": "%"})
    result = await _reconfigure(
        hass,
        entry,
        {"car_name": "Car A2", "soc_sensor": "sensor.car_b_soc", "connection_sensor": ""},
    )
    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.title == "Car A2"
    assert entry.data["soc_sensor"] == "sensor.car_b_soc"
    assert entry.data.get("connection_sensor") in ("", None)
    assert entry.unique_id == "sensor.car_b_soc|switch.wallbox"


async def test_reconfigure_aborts_when_charger_already_used(hass: HomeAssistant) -> None:
    register_core_services(hass)
    await async_setup_base_entities(hass)
    first = MockConfigEntry(
        domain=DOMAIN,
        title="Car A",
        data=BASE_CONFIG,
        unique_id="sensor.car_a_soc|switch.wallbox",
    )
    first.add_to_hass(hass)
    second = MockConfigEntry(
        domain=DOMAIN,
        title="Car B",
        data={
            **BASE_CONFIG,
            "car_name": "Car B",
            "soc_sensor": "sensor.car_b_soc",
            "location_entity": "device_tracker.car_b",
            "connection_sensor": "binary_sensor.car_b_plugged",
        },
        unique_id="sensor.car_b_soc|switch.wallbox",
    )
    second.add_to_hass(hass)
    result = await _reconfigure(
        hass, second, {"soc_sensor": "sensor.car_a_soc", "charger_switch": "switch.wallbox"}
    )
    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reconfigure_aborts_if_duplicate_appears_before_save(
    hass: HomeAssistant,
) -> None:
    register_core_services(hass)
    await async_setup_base_entities(hass)
    hass.states.async_set("sensor.car_c_soc", "40", {"unit_of_measurement": "%"})
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Car A",
        data=BASE_CONFIG,
        unique_id="sensor.car_a_soc|switch.wallbox",
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "entry_id": entry.entry_id,
        },
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "car_name": "Car A",
            "soc_sensor": "sensor.car_c_soc",
            "battery_capacity_kwh": 60,
            "location_entity": "device_tracker.car_a",
            "home_zone": "zone.home",
        },
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "charger_switch": "switch.wallbox",
            "phases": 3,
            "voltage": 230,
            "charging_efficiency": 0.9,
            "stop_manual_charging": True,
        },
    )
    conflict = MockConfigEntry(
        domain=DOMAIN,
        title="Car C",
        data={**BASE_CONFIG, "soc_sensor": "sensor.car_c_soc"},
        unique_id="sensor.car_c_soc|switch.wallbox",
    )
    conflict.add_to_hass(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "price_sensor": "sensor.zonneplan_price",
            "price_adapter": "zonneplan",
            "generic_attribute": "forecast",
            "generic_start_field": "start",
            "generic_end_field": "end",
            "generic_price_field": "price",
            "generic_price_multiplier": 1.0,
            "negative_price_cap_soc": 100,
            "failsafe_safety_window_hours": 6,
        },
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "calendar_entity": "calendar.ev",
            "lookahead_days": 7,
            "all_day_deadline_time": "08:00:00",
            "fallback_behavior": "idle",
            "fallback_min_soc": 50,
            "calendar_refresh_minutes": 15,
        },
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "solar_start_threshold_w": 1400,
            "solar_stop_threshold_w": 1200,
            "solar_min_on_seconds": 60,
            "solar_min_off_seconds": 60,
            "solar_smoothing_samples": 3,
            "phase_switch_cooldown_seconds": 300,
        },
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"precondition_lead_minutes": 20, "precondition_keyword": ""},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "top_off_hold_soc": 80,
            "top_off_ready_before_minutes": 30,
            "top_off_min_lead_minutes": 45,
        },
    )
    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "already_configured"
