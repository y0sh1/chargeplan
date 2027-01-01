"""Tests for currency, diagnostics redaction, storage removal, restore, and locking."""

from __future__ import annotations

import asyncio
from pathlib import Path

from custom_components.chargeplan.const import DOMAIN
from custom_components.chargeplan.diagnostics import async_get_config_entry_diagnostics
from custom_components.chargeplan.helpers import price_currency
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.conftest import BASE_CONFIG, async_setup_base_entities, register_core_services


async def _setup(hass: HomeAssistant, **extra) -> MockConfigEntry:
    register_core_services(hass, events=[])
    await async_setup_base_entities(hass, soc=extra.pop("soc", 40))
    entry = MockConfigEntry(domain=DOMAIN, title="Car A", data={**BASE_CONFIG, **extra})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_session_cost_uses_price_currency_then_hass_currency(
    hass: HomeAssistant,
) -> None:
    hass.states.async_set(
        "sensor.zonneplan_price",
        "0.25",
        {"unit_of_measurement": "USD/kWh", "forecast": []},
    )
    assert price_currency(hass, "sensor.zonneplan_price") == "USD"
    hass.states.async_set("sensor.zonneplan_price", "0.25", {"currency": "SEK"})
    assert price_currency(hass, "sensor.zonneplan_price") == "SEK"
    hass.config.currency = "USD"
    hass.states.async_set("sensor.zonneplan_price", "0.25", {})
    assert price_currency(hass, "sensor.zonneplan_price") == "USD"
    assert price_currency(hass, "sensor.zonneplan_price") != "EUR"

    entry = await _setup(hass)
    hass.config.currency = "USD"
    state = hass.states.get("sensor.zonneplan_price")
    assert state is not None
    hass.states.async_set(
        "sensor.zonneplan_price",
        state.state,
        {key: value for key, value in state.attributes.items() if key != "unit_of_measurement"},
    )
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    cost = hass.states.get("sensor.car_a_estimated_session_cost")
    assert cost is not None
    assert cost.attributes.get("unit_of_measurement") == "USD"
    assert cost.attributes.get("unit_of_measurement") != "EUR"


async def test_diagnostics_redact_identifying_data(hass: HomeAssistant) -> None:
    entry = await _setup(hass, home_zone="zone.home")
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    dumped = str(diagnostics)
    assert "Car A" not in dumped
    assert "device_tracker.car_a" not in dumped
    assert "calendar.ev" not in dumped
    assert "switch.wallbox" not in dumped
    assert "zone.home" not in dumped
    assert diagnostics["entry"]["title"] == "**REDACTED**"
    assert diagnostics["entry"]["data"]["location_entity"] == "**REDACTED**"
    assert diagnostics["entry"]["data"]["calendar_entity"] == "**REDACTED**"
    assert diagnostics["chargers"][0]["entity_id"] == "**REDACTED**"


async def test_remove_entry_deletes_own_stores(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    entry_id = entry.entry_id
    assert await hass.config_entries.async_remove(entry_id)
    await hass.async_block_till_done()
    for suffix in ("charger", "limit", "preconditioning"):
        store = Store(hass, 1, f"{DOMAIN}.{entry_id}.{suffix}")
        assert await store.async_load() is None
        path = Path(hass.config.path(".storage", f"{DOMAIN}.{entry_id}.{suffix}"))
        assert not path.exists()


async def test_release_restores_original_current_unless_user_changed_it(
    hass: HomeAssistant,
) -> None:
    entry = await _setup(
        hass,
        charger_current_entity="number.wallbox_current",
        precondition_entity="switch.cabin",
    )
    coordinator = entry.runtime_data
    coordinator.settings.preconditioning_enabled = True
    from datetime import timedelta

    from custom_components.chargeplan.calendar_parser import CalendarTarget
    from homeassistant.util import dt as dt_util

    hass.states.async_set("switch.cabin", "off")
    coordinator._calendar_target = CalendarTarget(
        80,
        dt_util.now() + timedelta(minutes=10),
        "Car A 80%",
        None,
        "idle",
        True,
        True,
        event_key="restore",
    )
    coordinator._calendar_fetched_at = dt_util.now()
    coordinator._force_calendar = False
    hass.states.async_set("sensor.car_a_soc", "80")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert float(hass.states.get("number.wallbox_current").state) == 6.0
    assert coordinator._charger._original_current == 16.0

    hass.states.async_set("binary_sensor.car_a_plugged", "off")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert float(hass.states.get("number.wallbox_current").state) == 16.0

    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": "number.wallbox_current", "value": 16},
        blocking=True,
    )
    hass.states.async_set("binary_sensor.car_a_plugged", "on")
    await coordinator.async_refresh()
    coordinator._calendar_target = CalendarTarget(
        80,
        dt_util.now() + timedelta(minutes=10),
        "Car A 80%",
        None,
        "idle",
        True,
        True,
        event_key="restore-2",
    )
    coordinator._calendar_fetched_at = dt_util.now()
    coordinator._force_calendar = False
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    coordinator.settings.planner_enabled = False
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": "number.wallbox_current", "value": 12},
        blocking=True,
    )
    hass.states.async_set("binary_sensor.car_a_plugged", "off")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert float(hass.states.get("number.wallbox_current").state) == 12.0


async def test_reload_does_not_restore_charger_current(hass: HomeAssistant) -> None:
    entry = await _setup(hass, charger_current_entity="number.wallbox_current")
    coordinator = entry.runtime_data
    coordinator.settings.boost_enabled = True
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    commanded = float(hass.states.get("number.wallbox_current").state)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert float(hass.states.get("number.wallbox_current").state) == commanded


async def test_restore_phase_modes_and_unknown_values(hass: HomeAssistant) -> None:
    from custom_components.chargeplan.charger_controller import (
        ChargerController,
        _entity_float,
        _optional_float,
    )
    from custom_components.chargeplan.helpers import price_currency
    from homeassistant.components.select import SelectEntity

    from tests.conftest import FakeNumber, _async_component, async_add_fake_entities

    assert _optional_float("bad") is None
    assert _optional_float("") is None
    hass.states.async_set("number.bad", "nope")
    assert _entity_float(hass, "number.bad") is None
    hass.states.async_set("sensor.blank", "1", {"unit_of_measurement": "  "})
    assert price_currency(hass, "sensor.blank") == hass.config.currency
    hass.states.async_set("sensor.euro", "1", {"unit_of_measurement": "€/kWh"})
    assert price_currency(hass, "sensor.euro") == "EUR"

    await async_add_fake_entities(hass, extra_switches=["switch.phase"])
    number = await _async_component(hass, "number")
    phase_number = FakeNumber("number.phase", 1)
    phase_number._attr_native_max_value = 3
    phase_number._attr_native_min_value = 1
    await number.async_add_entities([phase_number])
    select_component = await _async_component(hass, "select")

    class FakeSelect(SelectEntity):
        _attr_options = ["1", "3"]
        _attr_current_option = "1"

        def __init__(self) -> None:
            self.entity_id = "select.phase"
            self._attr_unique_id = "select.phase"
            self._attr_name = "phase"

        async def async_select_option(self, option: str) -> None:
            self._attr_current_option = option
            self.async_write_ha_state()

    await select_component.async_add_entities([FakeSelect()])
    await hass.async_block_till_done()

    select = ChargerController(
        hass,
        {
            "charger_switch": "switch.wallbox",
            "phase_mode_entity": "select.phase",
            "phase_1_value": "1",
            "phase_3_value": "3",
        },
        "entry-phase-restore",
    )
    select._original_phase = "1"
    select._commanded_phase = "3"
    hass.states.async_set("select.phase", "3")
    await select.async_restore_originals()
    assert hass.states.get("select.phase").state == "1"

    number_phase = ChargerController(
        hass,
        {
            "charger_switch": "switch.wallbox",
            "phase_mode_entity": "number.phase",
            "phase_1_value": "1",
            "phase_3_value": "3",
        },
        "entry-phase-number",
    )
    number_phase._original_phase = "1"
    number_phase._commanded_phase = "3.0"
    await number_phase.async_apply(
        should_charge=True,
        current_a=None,
        phases=3,
        stop_manual=False,
        allow_commands=True,
    )
    number_phase._original_phase = "1"
    number_phase._commanded_phase = hass.states.get("number.phase").state
    await number_phase.async_restore_originals()
    assert float(hass.states.get("number.phase").state) == 1.0

    switch_phase = ChargerController(
        hass,
        {
            "charger_switch": "switch.wallbox",
            "phase_mode_entity": "switch.phase",
            "phase_1_value": "1",
            "phase_3_value": "3",
        },
        "entry-phase-switch",
    )
    await switch_phase.async_apply(
        should_charge=True,
        current_a=None,
        phases=3,
        stop_manual=False,
        allow_commands=True,
    )
    await hass.async_block_till_done()
    await switch_phase.async_restore_originals()
    assert hass.states.get("switch.phase").state == "off"

    unknown = ChargerController(
        hass,
        {"charger_switch": "switch.wallbox", "charger_current_entity": "number.wallbox_current"},
        "entry-unknown",
    )
    unknown._original_current = 16
    unknown._commanded_current = 6
    hass.states.async_set("number.wallbox_current", "unavailable")
    await unknown.async_restore_originals()
    assert unknown._original_current == 16

    bad_phase = ChargerController(
        hass,
        {
            "charger_switch": "switch.wallbox",
            "phase_mode_entity": "number.phase",
        },
        "entry-bad-phase",
    )
    bad_phase._original_phase = "bad"
    bad_phase._commanded_phase = hass.states.get("number.phase").state
    await bad_phase.async_restore_originals()
    assert bad_phase._original_phase == "bad"
    hass.states.async_set("number.phase", "unavailable")
    bad_phase._original_phase = "1"
    await bad_phase.async_restore_originals()
    assert bad_phase._original_phase == "1"


async def test_overlapping_refreshes_are_serialized(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    coordinator = entry.runtime_data
    active = 0
    max_active = 0
    original = coordinator._async_run_control_loop_locked

    async def _slow():
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0.05)
        try:
            return await original()
        finally:
            active -= 1

    coordinator._async_run_control_loop_locked = _slow
    await asyncio.gather(coordinator.async_refresh(), coordinator.async_refresh())
    assert max_active == 1
