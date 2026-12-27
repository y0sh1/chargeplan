"""Coordinator priority and integration tests."""

from __future__ import annotations

from datetime import timedelta

from custom_components.ev_charge_planner.const import DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.conftest import BASE_CONFIG, async_setup_base_entities, register_core_services


async def _setup_entry(hass: HomeAssistant, events=None, **entity_kwargs):
    now = dt_util.now()
    calls = register_core_services(hass, events=events)
    await async_setup_base_entities(hass, now=now, **entity_kwargs)
    entry = MockConfigEntry(domain=DOMAIN, title="Car A", data=BASE_CONFIG)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN]["coordinators"][entry.entry_id]
    return entry, coordinator, calls, now


def _deadline_event(now, hours=8, summary="Car A 80%"):
    start = now + timedelta(hours=1)
    end = now + timedelta(hours=hours)
    return {
        "summary": summary,
        "start": start.isoformat(),
        "end": end.isoformat(),
    }


async def test_priority_away_unplugged_idle(hass: HomeAssistant) -> None:
    entry, coordinator, calls, now = await _setup_entry(
        hass, events=[], location="not_home", plugged="off"
    )
    assert coordinator.data.mode == "away"

    hass.states.async_set("device_tracker.car_a", "home")
    hass.states.async_set("binary_sensor.car_a_plugged", "off")
    await coordinator.async_refresh()
    assert coordinator.data.mode == "unplugged"


async def test_boost_failsafe_and_preconditioning_modes(hass: HomeAssistant) -> None:
    now = dt_util.now()
    event = _deadline_event(now, hours=10)
    entry, coordinator, calls, _ = await _setup_entry(hass, events=[event], soc=40)
    coordinator.settings.boost_enabled = True
    await coordinator.async_refresh()
    assert coordinator.data.mode == "boost"
    assert hass.states.get("switch.wallbox").state == "on"

    coordinator.settings.boost_enabled = False
    hass.states.async_set("sensor.car_a_soc", "20")
    # Tight deadline: 20 minutes left, large energy needed.
    coordinator._force_calendar = True
    # Replace calendar service response by refreshing after monkeypatching fetch.
    async def _target(*args, **kwargs):
        from custom_components.ev_charge_planner.calendar_parser import CalendarTarget

        return CalendarTarget(
            90,
            now + timedelta(minutes=20),
            "Car A 90%",
            None,
            "idle",
            True,
            True,
        )

    coordinator._calendar_target = await _target()
    coordinator._calendar_fetched_at = now
    coordinator._force_calendar = False
    await coordinator.async_refresh()
    # Calendar refresh may overwrite unless we keep force off and fetched recent.
    coordinator._calendar_target = await _target()
    coordinator._force_calendar = False
    await coordinator.async_refresh()
    assert coordinator.data.mode == "failsafe"
    assert coordinator.data.failsafe_reason == "insufficient_time"

    coordinator.settings.preconditioning_enabled = True
    hass.states.async_set("sensor.car_a_soc", "90")
    coordinator._calendar_target = await _target()
    # Move deadline so we are inside the 20 minute window and target is reached.
    from custom_components.ev_charge_planner.calendar_parser import CalendarTarget

    coordinator._calendar_target = CalendarTarget(
        90,
        dt_util.now() + timedelta(minutes=10),
        "Car A 90%",
        None,
        "idle",
        True,
        True,
    )
    coordinator._force_calendar = False
    coordinator._calendar_fetched_at = dt_util.now()
    await coordinator.async_refresh()
    assert coordinator.data.mode == "preconditioning"
    assert hass.states.get("switch.wallbox").state == "on"


async def test_planner_disabled_sends_no_commands(hass: HomeAssistant) -> None:
    entry, coordinator, calls, now = await _setup_entry(hass, events=[])
    coordinator.settings.planner_enabled = False
    hass.states.async_set("switch.wallbox", "off")
    await coordinator.async_refresh()
    assert coordinator.data.mode == "idle"
    assert "switch.wallbox" not in calls["switch_on"]


async def test_import_surplus_sensor_is_zero(hass: HomeAssistant) -> None:
    _, coordinator, _, _ = await _setup_entry(hass, events=[])
    hass.states.async_set("sensor.p1_net", "12270", {"unit_of_measurement": "W"})
    await coordinator.async_refresh()
    assert coordinator.data.surplus_w == 0.0
    surplus = hass.states.get("sensor.car_a_available_solar_surplus")
    assert surplus is not None
    assert float(surplus.state) == 0.0


async def test_unavailable_pv_caps_surplus_at_zero(hass: HomeAssistant) -> None:
    data = {**BASE_CONFIG, "pv_power_sensor": "sensor.pv_power"}
    now = dt_util.now()
    register_core_services(hass, events=[])
    await async_setup_base_entities(hass, now=now)
    hass.states.async_set("sensor.p1_net", "-2500", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.pv_power", "unavailable", {"unit_of_measurement": "W"})
    entry = MockConfigEntry(domain=DOMAIN, title="Car A", data=data)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN]["coordinators"][entry.entry_id]
    await coordinator.async_refresh()
    assert coordinator.data.surplus_w == 0.0

    hass.states.async_set("sensor.pv_power", "unknown", {"unit_of_measurement": "W"})
    await coordinator.async_refresh()
    assert coordinator.data.surplus_w == 0.0


async def test_missing_pv_sensor_does_not_cap_export_surplus(hass: HomeAssistant) -> None:
    _, coordinator, _, _ = await _setup_entry(hass, events=[])
    hass.states.async_set("sensor.p1_net", "-2500", {"unit_of_measurement": "W"})
    await coordinator.async_refresh()
    assert coordinator.data.surplus_w == 2500.0
