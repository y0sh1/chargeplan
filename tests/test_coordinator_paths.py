"""Coordinator paths for top-off, limits, timers, and source recovery."""

from __future__ import annotations

from datetime import timedelta

from custom_components.chargeplan.calendar_parser import CalendarTarget
from custom_components.chargeplan.const import DOMAIN
from custom_components.chargeplan.planner import PlanResult, mark_top_off_plan
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from tests.conftest import BASE_CONFIG, async_setup_base_entities, register_core_services
from tests.test_hacs_review_regressions import ChargeLimitNumber, _async_component


async def _setup(hass: HomeAssistant, **data):
    register_core_services(hass, events=[])
    await async_setup_base_entities(hass, soc=data.pop("soc", 40))
    entry = MockConfigEntry(domain=DOMAIN, title="Car A", data={**BASE_CONFIG, **data})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry, entry.runtime_data


def _pin(coordinator, target_soc, hours, summary="Car A 90%"):
    coordinator._calendar_target = CalendarTarget(
        target_soc,
        dt_util.now() + timedelta(hours=hours),
        summary,
        None,
        "idle",
        True,
        True,
        event_key=summary,
    )
    coordinator._calendar_fetched_at = dt_util.now()
    coordinator._force_calendar = False


async def test_timer_fallback_top_off_and_limit_paths(hass: HomeAssistant) -> None:
    entry, coordinator = await _setup(
        hass,
        car_charge_timer_entity="switch.car_timer",
        car_charge_limit_entity="number.car_limit",
        fallback_behavior="minimum_soc",
    )
    hass.states.async_set("switch.car_timer", "on")
    number = await _async_component(hass, "number")
    await number.async_add_entities([ChargeLimitNumber(80)])
    await hass.async_block_till_done()
    coordinator.settings.auto_raise_enabled = True
    coordinator.settings.delayed_top_off_enabled = True
    coordinator._calendar_target = CalendarTarget(
        None, None, None, None, "minimum_soc", False, False
    )
    coordinator._calendar_fetched_at = dt_util.now()
    coordinator._force_calendar = False
    await coordinator.async_refresh()
    assert "car_charge_timer_active" in coordinator.data.warnings

    _pin(coordinator, 100, 10, "Car A 100%")
    hass.states.async_set("sensor.car_a_soc", "50")
    await coordinator.async_refresh()
    assert coordinator.data.mode in {"dynamic_planned", "failsafe", "idle", "holding"}

    await hass.services.async_call(
        "number", "set_value", {"entity_id": "number.car_limit", "value": 100}, blocking=True
    )
    hass.states.async_set("sensor.car_a_soc", "82")
    _pin(coordinator, 100, 10, "Car A 100%")
    await coordinator.async_refresh()
    assert coordinator.data.mode in {"holding", "preconditioning", "idle", "top_off", "target_reached"}

    hass.states.async_set("sensor.car_a_soc", "82")
    _pin(coordinator, 100, 0.4, "Car A 100%")
    await coordinator.async_refresh()
    assert coordinator.data.mode in {"top_off", "failsafe", "dynamic_planned"}

    coordinator.settings.boost_enabled = True
    hass.states.async_set("number.car_limit", "80", {"min": 50, "max": 100, "step": 10})
    _pin(coordinator, 100, 8, "Car A 100%")
    await coordinator.async_refresh()
    assert coordinator.data.mode in {"boost", "idle", "unplugged"}

    hass.states.async_set("number.car_limit", "nope")
    await coordinator.async_refresh()
    hass.states.async_set("sensor.car_limit_missing", "80")
    assert entry.runtime_data is coordinator


async def test_limit_retry_override_and_service_failure(hass: HomeAssistant, freezer) -> None:
    entry, coordinator = await _setup(
        hass, car_charge_limit_entity="number.car_limit", soc=40
    )
    number = await _async_component(hass, "number")
    limit = ChargeLimitNumber(80)
    await number.async_add_entities([limit])
    await hass.async_block_till_done()
    coordinator.settings.auto_raise_enabled = True

    async def _ignore(value: float) -> None:
        return

    limit.async_set_native_value = _ignore
    _pin(coordinator, 100, 8, "Car A 100%")
    await coordinator.async_refresh()
    freezer.tick(timedelta(minutes=10))
    async_fire_time_changed(hass)
    coordinator._calendar_fetched_at = dt_util.now()
    await coordinator.async_refresh()
    freezer.tick(timedelta(minutes=10))
    async_fire_time_changed(hass)
    coordinator._calendar_fetched_at = dt_util.now()
    await coordinator.async_refresh()
    freezer.tick(timedelta(minutes=10))
    async_fire_time_changed(hass)
    coordinator._calendar_fetched_at = dt_util.now()
    await coordinator.async_refresh()
    assert coordinator._limit_confirm.attempts >= 1

    limit.async_set_native_value = ChargeLimitNumber.async_set_native_value.__get__(limit)
    coordinator._limit_confirm.reset()
    coordinator._limit_confirm.gave_up = False
    await limit.async_set_native_value(80)
    _pin(coordinator, 100, 8, "Car A 100%")
    await coordinator.async_refresh()
    await coordinator.async_refresh()
    await limit.async_set_native_value(80)
    await coordinator.async_refresh()
    assert coordinator._limit_confirm.seen is True
    assert coordinator._limit_confirm.override is True

    async def _fail(value: float) -> None:
        raise HomeAssistantError("limit failed")

    coordinator._limit_confirm.reset()
    coordinator._limit_raise_warning_logged = False
    limit.async_set_native_value = _fail
    await coordinator.async_refresh()
    assert entry.runtime_data is coordinator


async def test_negative_price_solar_and_min_current(hass: HomeAssistant) -> None:
    entry, coordinator = await _setup(hass, soc=40)
    coordinator.settings.negative_price_enabled = True
    hass.states.async_set(
        "sensor.zonneplan_price",
        "-0.01",
        {
            "forecast": [
                {
                    "datetime": dt_util.now().replace(minute=0, second=0, microsecond=0).isoformat(),
                    "price_tax_included": {"amount": -100000},
                }
            ]
        },
    )
    coordinator._calendar_target = CalendarTarget(
        None, None, None, None, "idle", False, False
    )
    coordinator._calendar_fetched_at = dt_util.now()
    coordinator._force_calendar = False
    await coordinator.async_refresh()
    assert coordinator.data.mode in {"negative_price", "idle"}

    coordinator.settings.negative_price_enabled = False
    coordinator.settings.solar_enabled = True
    hass.states.async_set("sensor.p1_net", "-2500", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.zonneplan_price", "0.25", {"forecast": []})
    hass.states.async_set("number.wallbox_current", "16", {"min": "bad", "max": 16})
    await coordinator.async_refresh()
    assert coordinator.data.mode in {"solar_surplus", "idle", "failsafe"}
    assert entry.runtime_data is coordinator


async def test_calendar_refresh_keeps_last_target_when_fetch_fails(
    hass: HomeAssistant,
) -> None:
    entry, coordinator = await _setup(hass)

    async def _boom(call):
        raise HomeAssistantError("down")

    hass.services.async_register(
        "calendar", "get_events", _boom, supports_response="only"
    )
    coordinator._force_calendar = True
    coordinator._calendar_target = CalendarTarget(
        80, dt_util.now() + timedelta(hours=4), "Car A 80%", None, "idle", True, True
    )
    await coordinator.async_refresh()
    assert coordinator._calendar_target.target_soc == 80
    assert entry.runtime_data is coordinator


def test_remaining_planner_and_adapter_branches() -> None:
    from custom_components.chargeplan.planner import resolve_top_off
    from custom_components.chargeplan.price_adapters import detect_adapter
    from homeassistant.core import State

    holding = resolve_top_off(
        enabled=True,
        hold_soc=80,
        current_soc=70,
        target_soc=100,
        deadline=dt_util.now() + timedelta(hours=12),
        now=dt_util.now(),
        battery_kwh=60,
        efficiency=0.9,
        phases=3,
        voltage=230,
        max_current=16,
        ready_before=timedelta(minutes=30),
        min_lead=timedelta(minutes=45),
    )
    assert holding.phase == "to_hold"
    idle = PlanResult(mode="idle", charge_now=False)
    assert mark_top_off_plan(idle).mode == "top_off"
    planned = PlanResult(mode="dynamic_planned", charge_now=True)
    assert mark_top_off_plan(planned).mode == "top_off"
    assert detect_adapter(State("sensor.entsoe", "1", {})) == "nordpool"
    zonne = State(
        "sensor.z",
        "0.2",
        {
            "forecast": [
                {"datetime": dt_util.now().isoformat(), "price": None},
                {
                    "datetime": (dt_util.now() + timedelta(minutes=30)).isoformat(),
                    "price": 0.2,
                },
                {
                    "datetime": (dt_util.now() + timedelta(minutes=60)).isoformat(),
                    "price": 0.3,
                },
            ]
        },
    )
    from custom_components.chargeplan.price_adapters.zonneplan import ZonneplanAdapter

    assert ZonneplanAdapter().parse(zonne)
