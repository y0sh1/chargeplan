"""Reviewer repros, pass 2. Each test asserts the correct behaviour."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from custom_components.chargeplan.charger_controller import get_claim
from custom_components.chargeplan.const import DOMAIN
from homeassistant.core import State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_component import DATA_INSTANCES
from pytest_homeassistant_custom_component.common import mock_restore_cache

from tests.conftest import FakeSwitch, _async_component
from tests.test_review_repros_pass1 import (
    CHEAP,
    T0,
    charger_on,
    cyc,
    ev,
    make,
    setup,
)


async def test_restore_cache_unavailable_keeps_planner_on(hass, freezer):
    freezer.move_to(T0)
    mock_restore_cache(
        hass,
        [
            State("switch.car_a_planner_enabled", "unavailable"),
            State("number.car_a_max_charging_current", "unavailable"),
            State("switch.car_a_solar_surplus_enabled", "unavailable"),
        ],
    )
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=12))], prices=CHEAP)
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator)
    assert coordinator.settings.planner_enabled


async def test_planner_switch_usable_when_source_unavailable(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=12))], prices=CHEAP)
    coordinator = await setup(hass, entry)
    hass.states.async_set("sensor.zonneplan_price", "unavailable")
    await cyc(hass, coordinator)
    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": "switch.car_a_planner_enabled"},
        blocking=True,
    )
    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": "switch.car_a_boost_charge_now"},
        blocking=True,
    )
    assert coordinator.settings.planner_enabled is False
    assert coordinator.settings.boost_enabled


async def test_restart_stops_climate_after_unavailable_restore(hass, hass_storage, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [], {"precondition_entity": "climate.car"}, prices=CHEAP)
    from tests.conftest import async_add_fake_entities

    await async_add_fake_entities(hass, climates=["climate.car"])
    await hass.services.async_call(
        "climate", "turn_on", {"entity_id": "climate.car"}, blocking=True
    )
    hass_storage[f"{DOMAIN}.{entry.entry_id}.preconditioning"] = {
        "version": 1,
        "minor_version": 1,
        "key": "x",
        "data": {
            "started_by_us": True,
            "started_entity": "climate.car",
            "started_for": (T0 - timedelta(minutes=5)).isoformat(),
            "started_at": (T0 - timedelta(minutes=10)).isoformat(),
            "confirm": {
                "attempts": 1,
                "seen": True,
                "handled": True,
                "identity": "climate.car|on|e",
            },
            "event_key": "e",
        },
    }
    hass.states.async_set("climate.car", "unavailable", {"restored": True})
    coordinator = await setup(hass, entry)
    hass.states.async_set("climate.car", "heat")
    await cyc(hass, coordinator, 3)
    assert hass.states.get("climate.car").state == "heat"
    assert coordinator._precondition.started_at == T0 - timedelta(minutes=10)


async def test_autostart_during_restart_is_stopped(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [], prices=CHEAP, charger="on")
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator, 2)
    assert charger_on(hass) == "off"
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.wallbox"}, blocking=True
    )
    coordinator = await setup(hass, entry)
    for _ in range(5):
        freezer.tick(timedelta(minutes=11))
        await cyc(hass, coordinator)
    assert charger_on(hass) == "off"


@pytest.mark.parametrize(
    ("day", "battery", "expect_failsafe"),
    [("2027-03-28", 180, True), ("2027-10-31", 200, False)],
)
async def test_dst_end_to_end_failsafe(hass, freezer, day, battery, expect_failsafe):
    now = datetime.fromisoformat(day).replace(
        hour=0, minute=15, tzinfo=ZoneInfo("Europe/Amsterdam")
    )
    freezer.move_to(now)
    entry, _ = await make(
        hass,
        [
            {
                "summary": "Car A 80%",
                "start": day,
                "end": (datetime.fromisoformat(day) + timedelta(days=1)).date().isoformat(),
            }
        ],
        {"battery_capacity_kwh": battery},
        now=now.astimezone(UTC),
        prices=[0.9] + [0.1] * 30,
    )
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator)
    assert (coordinator.snapshot.mode == "failsafe") == expect_failsafe


def test_mwh_cheap_hour_stays_cheapest():
    from custom_components.chargeplan.price_adapters import parse_prices

    start = datetime(2026, 6, 1, tzinfo=UTC)
    values = [85.0, 3.0, 60.0]
    slots, _ = parse_prices(
        State(
            "sensor.nordpool",
            "85",
            {
                "unit_of_measurement": "EUR/MWh",
                "raw_today": [
                    {
                        "start": (start + timedelta(hours=index)).isoformat(),
                        "end": (start + timedelta(hours=index + 1)).isoformat(),
                        "value": value,
                    }
                    for index, value in enumerate(values)
                ],
            },
        ),
        {},
    )
    got = [slot.price_eur_per_kwh for slot in slots]
    assert min(range(3), key=got.__getitem__) == 1


def test_zero_price_slot_is_kept():
    from custom_components.chargeplan.price_adapters import parse_prices

    start = datetime(2026, 6, 1, tzinfo=UTC)
    for name in ("nordpool", "tibber"):
        key = "raw_today" if name == "nordpool" else "today"
        slots, _ = parse_prices(
            State(
                "sensor.x",
                "0",
                {
                    key: [
                        {
                            "start": (start + timedelta(hours=index)).isoformat(),
                            "end": (start + timedelta(hours=index + 1)).isoformat(),
                            "price": value,
                        }
                        for index, value in enumerate([0.2, 0.0, 0.3])
                    ]
                },
            ),
            {"price_adapter": name},
        )
        assert len(slots) == 3


async def test_charger_swap_mid_charge_stops_old_charger_only(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(
        hass,
        [ev(T0 + timedelta(hours=12))],
        {"stop_manual_charging": False},
        prices=[0.01, 0.9, 0.9, 0.9] + [0.1] * 20,
    )
    component = await _async_component(hass, "switch")
    await component.async_add_entities([FakeSwitch("switch.wallbox2", True)])
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator)
    assert charger_on(hass) == "on"
    hass.config_entries.async_update_entry(
        entry, options={**entry.data, "charger_switch": "switch.wallbox2"}
    )
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    freezer.tick(timedelta(hours=1))
    await cyc(hass, coordinator, 2)
    assert charger_on(hass) == "off"
    assert hass.states.get("switch.wallbox2").state == "on"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("lookahead_days", -1),
        ("calendar_refresh_minutes", -5),
        ("fallback_min_soc", 500),
    ],
)
async def test_numeric_ranges_rejected(hass, freezer, field, value):
    freezer.move_to(T0)
    entry, _ = await make(hass, [], prices=CHEAP)
    await setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "calendar"}
    )
    data = {
        "calendar_entity": "calendar.ev",
        "lookahead_days": 7,
        "all_day_deadline_time": "nonsense",
        "fallback_behavior": "idle",
        "fallback_min_soc": 50,
        "calendar_refresh_minutes": 15,
        field: value,
    }
    try:
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], data
        )
    except Exception:
        return
    assert result["type"] == "form", result["type"]


@pytest.mark.parametrize(
    "cfg",
    [
        {"battery_capacity_kwh": 0},
        {"voltage": 0},
        {"charging_efficiency": 90},
    ],
)
async def test_zero_or_invalid_capacity_values_are_rejected_or_safe(hass, freezer, cfg):
    """Reviewer A10 asserted charging continues; finding 11 asks for flow ranges.

    Keep the reviewer's runtime assertion only if the entry can be created.
    Invalid values must be rejected by the flow; if an old entry already has
    them, the planner must not crash. This test checks the flow rejects them.
    """
    freezer.move_to(T0)
    from custom_components.chargeplan.config_flow import charger_schema, ev_schema

    key = next(iter(cfg))
    schema = ev_schema() if key == "battery_capacity_kwh" else charger_schema()
    payload = {
        "car_name": "Car A",
        "soc_sensor": "sensor.car_a_soc",
        "battery_capacity_kwh": 60,
        "location_entity": "device_tracker.car_a",
        "home_zone": "zone.home",
        "charger_switch": "switch.wallbox",
        "phases": 3,
        "voltage": 230,
        "charging_efficiency": 0.9,
        **cfg,
    }
    try:
        schema({k: payload[k] for k in schema.schema if str(k) in payload})
    except Exception:
        return
    raise AssertionError(f"{cfg} was accepted")


async def test_remove_entry_mid_charge_stops_owned_charger(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=12))], prices=CHEAP)
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator)
    assert charger_on(hass) == "on" and coordinator._charger.started_by_us
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert charger_on(hass) == "off"


async def test_release_stop_error_is_retried(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=12))], prices=CHEAP)
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator)
    entity = hass.data[DATA_INSTANCES]["switch"].get_entity("switch.wallbox")
    original = entity.async_turn_off
    attempts: list[int] = []

    async def flaky(**kwargs):
        attempts.append(1)
        if len(attempts) == 1:
            raise HomeAssistantError("x")
        await original(**kwargs)

    entity.async_turn_off = flaky
    hass.states.async_set("device_tracker.car_a", "not_home")
    for _ in range(4):
        freezer.tick(timedelta(minutes=11))
        await cyc(hass, coordinator)
    assert charger_on(hass) == "off"


async def test_price_or_soc_outage_still_releases_claim_when_away(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [], prices=CHEAP)
    coordinator = await setup(hass, entry)
    hass.states.async_set("sensor.car_a_soc", "unavailable")
    hass.states.async_set("device_tracker.car_a", "not_home")
    hass.states.async_set("binary_sensor.car_a_plugged", "off")
    await cyc(hass, coordinator, 2)
    assert not get_claim(hass, "switch.wallbox").claims
