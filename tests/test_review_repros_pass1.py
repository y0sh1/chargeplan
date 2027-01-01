"""Reviewer repros, pass 1. Each test asserts the correct behaviour."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from custom_components.chargeplan.charger_controller import (
    ChargerController,
    claim_charger,
    release_charger,
)
from custom_components.chargeplan.const import DOMAIN
from custom_components.chargeplan.preconditioning import PreconditioningController
from homeassistant.components.number import NumberEntity
from homeassistant.core import HomeAssistant, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_component import DATA_INSTANCES
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.conftest import (
    BASE_CONFIG,
    FakeNumber,
    _async_component,
    async_add_fake_entities,
    async_setup_base_entities,
)

T0 = datetime(2026, 6, 1, 20, 5, tzinfo=UTC)
CHEAP = [0.01] + [0.3] * 30


def listen(hass: HomeAssistant, domain: str, service: str) -> list[dict]:
    calls: list[dict] = []

    @callback
    def _listener(event) -> None:
        if event.data["domain"] == domain and event.data["service"] == service:
            calls.append(dict(event.data["service_data"]))

    hass.bus.async_listen("call_service", _listener)
    return calls


def ev(end, soc=80, start=None, **kw):
    start = start or end - timedelta(hours=1)
    return {
        "summary": f"Car A {soc}%",
        "start": start.isoformat(),
        "end": end.isoformat(),
        **kw,
    }


async def make(hass, events, cfg=None, now=T0, prices=None, **base):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    await async_setup_base_entities(hass, now=now, prices=prices, **base)
    counter = {"n": 0, "fail": False}

    async def _get(call):
        counter["n"] += 1
        if counter["fail"]:
            raise HomeAssistantError("cloud down")
        return {"calendar.ev": {"events": list(events)}}

    hass.services.async_register(
        "calendar", "get_events", _get, supports_response=SupportsResponse.ONLY
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Car A",
        data={**BASE_CONFIG, **(cfg or {})},
        unique_id="sensor.car_a_soc|switch.wallbox",
        version=1,
        minor_version=2,
    )
    entry.add_to_hass(hass)
    return entry, counter


async def setup(hass, entry):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry.runtime_data


async def cyc(hass, coordinator, n=1):
    for _ in range(n):
        await coordinator.async_refresh()
        await hass.async_block_till_done()


def charger_on(hass) -> str:
    return hass.states.get("switch.wallbox").state


on = charger_on


class Limit(NumberEntity):
    _attr_should_poll = False
    _attr_native_min_value = 50
    _attr_native_max_value = 100
    _attr_native_step = 10

    def __init__(self, value, slow=False):
        self.entity_id = "number.car_limit"
        self._attr_unique_id = "lim"
        self._attr_name = "car_limit"
        self._attr_native_value = value
        self.slow = slow

    async def async_set_native_value(self, value):
        if not self.slow:
            self._attr_native_value = value
            self.async_write_ha_state()


async def add_limit(hass, value, slow=False):
    component = await _async_component(hass, "number")
    entity = Limit(value, slow)
    await component.async_add_entities([entity])
    await hass.async_block_till_done()
    return entity


async def test_restore_keeps_planner_and_max_current_during_source_outage(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=12))], prices=CHEAP)
    coordinator = await setup(hass, entry)
    assert coordinator.settings.planner_enabled
    num = next(
        state.entity_id
        for state in hass.states.async_all("number")
        if "max" in state.entity_id
    )
    await hass.services.async_call(
        "number", "set_value", {"entity_id": num, "value": 10}, blocking=True
    )
    await hass.async_block_till_done()
    assert coordinator.settings.max_current == 10
    hass.states.async_set("sensor.car_a_soc", "unavailable")
    await cyc(hass, coordinator)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("sensor.car_a_soc", "40")
    coordinator = entry.runtime_data
    await cyc(hass, coordinator)
    assert coordinator.settings.planner_enabled is True
    assert coordinator.settings.max_current == 10


async def test_failsafe_when_price_sensor_unavailable(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=5))], prices=[0.3] * 30)
    hass.states.async_set("sensor.zonneplan_price", "unavailable")
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator, 2)
    assert charger_on(hass) == "on"


async def test_charging_stops_at_target_when_price_unavailable(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=12))], prices=CHEAP)
    coordinator = await setup(hass, entry)
    assert charger_on(hass) == "on"
    hass.states.async_set("sensor.zonneplan_price", "unavailable")
    hass.states.async_set("sensor.car_a_soc", "95")
    freezer.tick(timedelta(hours=3))
    await cyc(hass, coordinator, 2)
    assert charger_on(hass) == "off"


async def test_climate_unavailable_at_window_end_still_stops(hass, freezer):
    freezer.move_to(T0)
    await async_add_fake_entities(hass, climates=["climate.car"])
    controller = PreconditioningController()
    end = T0 + timedelta(minutes=10)
    await controller.async_start(hass, "climate.car", end, event_key="e")
    await controller.async_start(hass, "climate.car", end, event_key="e")
    assert hass.states.get("climate.car").state == "heat"
    assert controller.started_by_us
    hass.states.async_set("climate.car", "unavailable")
    await controller.async_stop(hass, "climate.car")
    hass.states.async_set("climate.car", "heat")
    for _ in range(3):
        await controller.async_stop(hass, "climate.car")
    await hass.async_block_till_done()
    assert hass.states.get("climate.car").state == "off"


@pytest.mark.parametrize("user_off", [True, False])
async def test_connection_sensor_blip_is_not_unplug(hass, freezer, user_off):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=12))], prices=CHEAP)
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator)
    assert charger_on(hass) == "on"
    ons = listen(hass, "switch", "turn_on")
    offs = listen(hass, "switch", "turn_off")
    if user_off:
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": "switch.wallbox"}, blocking=True
        )
        await cyc(hass, coordinator, 2)
        assert charger_on(hass) == "off" and not ons
    offs.clear()
    hass.states.async_set("binary_sensor.car_a_plugged", "unavailable")
    await cyc(hass, coordinator)
    hass.states.async_set("binary_sensor.car_a_plugged", "on")
    await cyc(hass, coordinator)
    assert not ons and not offs


@pytest.mark.parametrize("case", ["planner_off", "away"])
async def test_limit_not_raised_when_planner_off_or_away(hass, freezer, case):
    freezer.move_to(T0)
    entry, _ = await make(
        hass,
        [ev(T0 + timedelta(hours=12), 100)],
        {"car_charge_limit_entity": "number.car_limit"},
        prices=CHEAP,
        location="not_home" if case == "away" else "home",
    )
    await add_limit(hass, 80)
    coordinator = await setup(hass, entry)
    coordinator.settings.planner_enabled = case != "planner_off"
    coordinator.settings.auto_raise_enabled = True
    calls = listen(hass, "number", "set_value")
    await cyc(hass, coordinator, 2)
    assert calls == []


async def test_limit_raise_once_on_slow_car_hold_failsafe(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(
        hass,
        [ev(T0 + timedelta(hours=3, minutes=40), 100)],
        {"car_charge_limit_entity": "number.car_limit"},
        prices=[0.3] * 30,
        soc=10,
    )
    await add_limit(hass, 70, slow=True)
    coordinator = await setup(hass, entry)
    coordinator.settings.auto_raise_enabled = True
    coordinator.settings.delayed_top_off_enabled = True
    calls = listen(hass, "number", "set_value")
    for _ in range(10):
        freezer.tick(timedelta(seconds=10))
        await cyc(hass, coordinator)
    values = [call["value"] for call in calls if call["entity_id"] == "number.car_limit"]
    assert len(values) <= 2


async def test_failed_stop_is_retried_when_stop_manual_off(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(
        hass,
        [ev(T0 + timedelta(hours=12))],
        {"stop_manual_charging": False},
        prices=CHEAP,
    )
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator)
    assert charger_on(hass) == "on" and coordinator._charger.started_by_us
    entity = hass.data[DATA_INSTANCES]["switch"].get_entity("switch.wallbox")
    original = entity.async_turn_off
    attempts = {"n": 0}

    async def flaky(**kwargs):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise HomeAssistantError("timeout")
        await original(**kwargs)

    entity.async_turn_off = flaky
    hass.states.async_set("sensor.car_a_soc", "85")
    for _ in range(6):
        freezer.tick(timedelta(minutes=11))
        await cyc(hass, coordinator)
    assert charger_on(hass) == "off"


async def test_climate_restarted_by_user_is_not_stopped(hass, freezer):
    freezer.move_to(T0)
    await async_add_fake_entities(hass, climates=["climate.car"])
    controller = PreconditioningController()
    end = T0 + timedelta(minutes=10)
    for _ in range(2):
        await controller.async_start(hass, "climate.car", end, event_key="e")
    await hass.services.async_call(
        "climate", "turn_off", {"entity_id": "climate.car"}, blocking=True
    )
    await controller.async_start(hass, "climate.car", end, event_key="e")
    assert controller._confirm.override
    await hass.services.async_call(
        "climate", "turn_on", {"entity_id": "climate.car"}, blocking=True
    )
    await controller.async_start(hass, "climate.car", end, event_key="e")
    await controller.async_stop(hass, "climate.car")
    assert hass.states.get("climate.car").state == "heat"


async def test_charger_restarted_by_user_not_stopped_when_stop_manual_off(
    hass, freezer
):
    freezer.move_to(T0)
    entry, _ = await make(
        hass,
        [ev(T0 + timedelta(hours=12))],
        {"stop_manual_charging": False},
        prices=[0.01, 0.9, 0.9, 0.9] + [0.1] * 20,
    )
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator)

    async def switch(service: str) -> None:
        await hass.services.async_call(
            "switch", service, {"entity_id": "switch.wallbox"}, blocking=True
        )

    await switch("turn_off")
    await cyc(hass, coordinator)
    await switch("turn_on")
    await cyc(hass, coordinator)
    freezer.tick(timedelta(hours=1))
    await cyc(hass, coordinator)
    assert charger_on(hass) == "on"


async def test_options_fallback_min_soc_applied(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [], {"fallback_behavior": "minimum_soc"}, prices=CHEAP)
    await setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "calendar"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "calendar_entity": "calendar.ev",
            "lookahead_days": 7,
            "all_day_deadline_time": "08:00:00",
            "fallback_behavior": "minimum_soc",
            "fallback_min_soc": 70,
            "calendar_refresh_minutes": 15,
        },
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    assert coordinator.settings.fallback_min_soc == 70


@pytest.mark.parametrize("value", ["abc", "80%"])
async def test_boost_target_validated(hass, freezer, value):
    freezer.move_to(T0)
    entry, _ = await make(hass, [], prices=CHEAP)
    await setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "prices"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "price_sensor": "sensor.zonneplan_price",
            "price_adapter": "zonneplan",
            "negative_price_cap_soc": 100,
            "failsafe_safety_window_hours": 6,
            "boost_target_soc": value,
        },
    )
    await hass.async_block_till_done()
    assert result["type"] == "form" and result["errors"]


async def test_unrelated_missing_entity_does_not_block_options_page(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [], {"pv_power_sensor": "sensor.gone"}, prices=CHEAP)
    await setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "top_off"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "top_off_hold_soc": 75,
            "top_off_ready_before_minutes": 30,
            "top_off_min_lead_minutes": 45,
            "top_off_taper_start_soc": 90,
            "top_off_taper_power_factor": 0.5,
        },
    )
    assert result["type"] == "create_entry"


async def test_reconfigure_can_clear_removed_optional_entity(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(
        hass, [], {"phase_mode_entity": "select.old_phase"}, prices=CHEAP
    )
    await setup(hass, entry)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "car_name": "Car A",
            "soc_sensor": "sensor.car_a_soc",
            "battery_capacity_kwh": 60,
            "location_entity": "device_tracker.car_a",
            "home_zone": "zone.home",
        },
    )
    assert result["step_id"] == "charger", result
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "charger_switch": "switch.wallbox",
            "phases": 3,
            "voltage": 230,
            "charging_efficiency": 0.9,
        },
    )
    assert result["step_id"] == "prices"


async def test_optional_text_and_number_fields_can_be_cleared(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(
        hass,
        [],
        {
            "price_adapter": "generic",
            "generic_price_field": "foo",
            "generic_price_multiplier": 0.001,
        },
        prices=CHEAP,
    )
    await setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "prices"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "price_sensor": "sensor.zonneplan_price",
            "price_adapter": "generic",
            "negative_price_cap_soc": 100,
            "failsafe_safety_window_hours": 6,
        },
    )
    await hass.async_block_till_done()
    assert entry.options.get("generic_price_field") in (None, "")
    assert entry.options.get("generic_price_multiplier") in (None, "")


def test_dst_all_day_deadline_uses_real_elapsed_time():
    from custom_components.chargeplan.calendar_parser import (
        event_deadline,
        parse_deadline_time,
    )
    from custom_components.chargeplan.planner import build_plan

    tz = ZoneInfo("Europe/Amsterdam")
    dt_util.set_default_time_zone(tz)
    try:
        for day, _wall in (("2027-03-28", 7.5), ("2027-10-31", None)):
            deadline = event_deadline(
                {"start": day, "end": "x"}, parse_deadline_time("08:00:00")
            )
            now = datetime.fromisoformat(day).replace(
                hour=0, minute=15, tzinfo=dt_util.DEFAULT_TIME_ZONE
            )
            real = (deadline.astimezone(UTC) - now.astimezone(UTC)).total_seconds() / 3600
            kwh = 7.25 * 11.04
            plan = build_plan(
                now=now,
                current_soc=0,
                target_soc=100,
                deadline=deadline,
                slots=[],
                battery_kwh=kwh,
                efficiency=1,
                phases=3,
                voltage=230,
                max_current=16,
                safety_window=timedelta(hours=1),
            )
            assert (plan.mode == "failsafe") == (real < 7.25), day
    finally:
        dt_util.set_default_time_zone(UTC)


async def test_restart_while_car_away_restores_charger(hass, hass_storage, freezer):
    freezer.move_to(T0)
    entry, _ = await make(
        hass, [], prices=CHEAP, location="not_home", plugged="off", charger="on"
    )
    hass_storage[f"{DOMAIN}.{entry.entry_id}.charger"] = {
        "version": 1,
        "minor_version": 1,
        "key": "x",
        "data": {
            "started_by_us": True,
            "original_current": 10,
            "commanded_current": 16,
        },
    }
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator, 2)
    assert charger_on(hass) == "off"
    assert float(hass.states.get("number.wallbox_current").state) == 10


async def test_user_current_survives_reload(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=12))], prices=CHEAP)
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": "number.wallbox_current", "value": 8},
        blocking=True,
    )
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator, 2)
    assert float(hass.states.get("number.wallbox_current").state) == 16
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": "number.wallbox_current", "value": 10},
        blocking=True,
    )
    await cyc(hass, coordinator, 2)
    assert float(hass.states.get("number.wallbox_current").state) == 10
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await cyc(hass, entry.runtime_data)
    assert float(hass.states.get("number.wallbox_current").state) == 10


async def test_calendar_failure_is_not_retried_every_cycle(hass, freezer):
    freezer.move_to(T0)
    entry, counter = await make(hass, [ev(T0 + timedelta(hours=12))], prices=CHEAP)
    coordinator = await setup(hass, entry)
    counter["fail"] = True
    freezer.tick(timedelta(minutes=16))
    counter["n"] = 0
    for _ in range(20):
        freezer.tick(timedelta(seconds=10))
        await cyc(hass, coordinator)
    assert counter["n"] <= 2


def test_price_scale_follows_unit_not_magnitude():
    from custom_components.chargeplan.price_adapters import parse_prices
    from homeassistant.core import State

    def state(values, unit):
        start = datetime(2026, 6, 1, tzinfo=UTC)
        return State(
            "sensor.nordpool",
            "1",
            {
                "unit_of_measurement": unit,
                "raw_today": [
                    {
                        "start": (start + timedelta(hours=index)).isoformat(),
                        "end": (start + timedelta(hours=index + 1)).isoformat(),
                        "value": value,
                    }
                    for index, value in enumerate(values)
                ],
            },
        )

    for unit, values in (("CZK/kWh", [3.1, 4.2, 6.5]), ("EUR/MWh", [85.0, 3.0, 60.0])):
        slots, _name = parse_prices(state(values, unit), {"price_adapter": "automatic"})
        got = [slot.price_eur_per_kwh for slot in slots]
        assert sorted(range(3), key=values.__getitem__) == sorted(
            range(3), key=got.__getitem__
        )


async def test_readonly_phase_sensor_gets_no_commands(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(
        hass,
        [ev(T0 + timedelta(hours=40))],
        {
            "phase_mode_entity": "sensor.phase",
            "phase_1_value": "1",
            "phase_3_value": "3",
        },
        prices=[0.01] * 6 + [0.3] * 50,
    )
    hass.states.async_set("sensor.phase", "1")
    coordinator = await setup(hass, entry)
    for _ in range(4):
        freezer.tick(timedelta(minutes=11))
        await cyc(hass, coordinator)
    assert "command_unconfirmed" not in coordinator.snapshot.warnings


async def test_startup_race_does_not_stop_charger_when_planner_off(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [], prices=CHEAP, charger="on")
    coordinator = await setup(hass, entry)
    planner = next(
        state.entity_id
        for state in hass.states.async_all("switch")
        if "planner" in state.entity_id
    )
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": planner}, blocking=True
    )
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.wallbox"}, blocking=True
    )
    await cyc(hass, coordinator)
    assert charger_on(hass) == "on"
    await hass.config_entries.async_unload(entry.entry_id)
    offs = listen(hass, "switch", "turn_off")
    original = hass.config_entries.async_forward_entry_setups

    async def forward(entry_obj, platforms):
        hass.states.async_set("sensor.p1_net", "777", {"unit_of_measurement": "W"})
        await original(entry_obj, platforms)

    hass.config_entries.async_forward_entry_setups = forward
    await setup(hass, entry)
    hass.config_entries.async_forward_entry_setups = original
    assert not offs


async def test_original_current_not_applied_to_swapped_entity(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=12))], prices=CHEAP)
    component = await _async_component(hass, "number")
    await component.async_add_entities([FakeNumber("number.new_current", 16)])
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": "number.wallbox_current", "value": 8},
        blocking=True,
    )
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator, 2)
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, "charger_current_entity": "number.new_current"}
    )
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    await cyc(hass, coordinator, 2)
    hass.states.async_set("binary_sensor.car_a_plugged", "off")
    await cyc(hass, coordinator)
    assert float(hass.states.get("number.new_current").state) == 16
    assert float(hass.states.get("number.wallbox_current").state) == 8


async def test_p1_blip_does_not_undo_user_stop_in_solar(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [], prices=CHEAP)
    hass.states.async_set("sensor.p1_net", "-9000", {"unit_of_measurement": "W"})
    coordinator = await setup(hass, entry)
    coordinator.settings.solar_enabled = True
    await cyc(hass, coordinator, 2)
    assert charger_on(hass) == "on"
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.wallbox"}, blocking=True
    )
    await cyc(hass, coordinator, 2)
    assert charger_on(hass) == "off"
    hass.states.async_set("sensor.p1_net", "unavailable")
    await cyc(hass, coordinator)
    hass.states.async_set("sensor.p1_net", "-9000", {"unit_of_measurement": "W"})
    await cyc(hass, coordinator)
    assert charger_on(hass) == "off"


async def test_shared_charger_does_not_restore_stale_original(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=12))], prices=CHEAP)
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": "number.wallbox_current", "value": 8},
        blocking=True,
    )
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator, 2)
    claim_charger(hass, "switch.wallbox", "B")
    await cyc(hass, coordinator)
    hass.states.async_set("binary_sensor.car_a_plugged", "off")
    await cyc(hass, coordinator)
    release_charger(hass, "switch.wallbox", "B")
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": "number.wallbox_current", "value": 13},
        blocking=True,
    )
    hass.states.async_set("binary_sensor.car_a_plugged", "on")
    await cyc(hass, coordinator, 2)
    hass.states.async_set("binary_sensor.car_a_plugged", "off")
    await cyc(hass, coordinator)
    assert float(hass.states.get("number.wallbox_current").state) == 13


async def test_plugin_starts_fresh_limit_intent(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(
        hass,
        [ev(T0 + timedelta(hours=60), 100)],
        {"car_charge_limit_entity": "number.car_limit"},
        prices=CHEAP,
    )
    await add_limit(hass, 80)
    coordinator = await setup(hass, entry)
    coordinator.settings.auto_raise_enabled = True
    await cyc(hass, coordinator, 2)
    assert float(hass.states.get("number.car_limit").state) == 100
    hass.states.async_set("binary_sensor.car_a_plugged", "off")
    await cyc(hass, coordinator)
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": "number.car_limit", "value": 80},
        blocking=True,
    )
    await cyc(hass, coordinator)
    hass.states.async_set("binary_sensor.car_a_plugged", "on")
    await cyc(hass, coordinator, 2)
    assert float(hass.states.get("number.car_limit").state) == 100


async def test_no_failsafe_after_all_day_deadline(hass, freezer):
    now = datetime(2026, 6, 2, 5, 58, tzinfo=UTC)
    freezer.move_to(now)
    entry, _ = await make(
        hass,
        [{"summary": "Car A 80%", "start": "2026-06-02", "end": "2026-06-03"}],
        now=now,
        prices=[0.3] * 30,
    )
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator)
    freezer.tick(timedelta(minutes=10))
    await cyc(hass, coordinator)
    assert charger_on(hass) == "off"


# Imported by pass 2 helpers.
_ = ChargerController
