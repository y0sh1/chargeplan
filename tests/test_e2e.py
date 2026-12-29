"""End-to-end planner scenarios."""

from __future__ import annotations

from datetime import timedelta

from custom_components.chargeplan.calendar_parser import CalendarTarget
from custom_components.chargeplan.const import DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.conftest import BASE_CONFIG, async_setup_base_entities, register_core_services


async def _entry(hass: HomeAssistant, data=None, events=None, **kwargs):
    now = dt_util.now()
    calls = register_core_services(hass, events=events)
    await async_setup_base_entities(hass, now=now, **kwargs)
    entry = MockConfigEntry(domain=DOMAIN, title=data.get("car_name", "Car A") if data else "Car A", data=data or BASE_CONFIG)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry, hass.data[DOMAIN]["coordinators"][entry.entry_id], calls, now


async def test_cheapest_slot_charging_before_event_end(hass: HomeAssistant) -> None:
    now = dt_util.now().replace(minute=0, second=0, microsecond=0)
    event = {
        "summary": "Car A 50%",
        "start": (now + timedelta(hours=1)).isoformat(),
        "end": (now + timedelta(hours=6)).isoformat(),
    }
    # Current hour is expensive; later hours cheaper. SoC already near target so one slot is enough.
    entry, coordinator, calls, _ = await _entry(
        hass,
        events=[event],
        soc=48,
        prices=[0.50, 0.05, 0.40, 0.45, 0.42, 0.41, 0.39, 0.38],
    )
    coordinator._calendar_target = CalendarTarget(
        50, now + timedelta(hours=6), "Car A 50%", None, "idle", True, True
    )
    coordinator._calendar_fetched_at = dt_util.now()
    coordinator._force_calendar = False
    await coordinator.async_refresh()
    assert coordinator.data.planned_slots
    cheapest = min(slot["price_eur_per_kwh"] for slot in coordinator.data.planned_slots)
    assert cheapest <= 0.05 + 1e-9


async def test_solar_surplus_with_hysteresis(hass: HomeAssistant) -> None:
    entry, coordinator, calls, now = await _entry(hass, events=[], soc=40)
    coordinator.settings.solar_enabled = True
    hass.states.async_set("sensor.p1_net", "-2500", {"unit_of_measurement": "W"})
    await coordinator.async_refresh()
    assert coordinator.data.mode == "solar_surplus"
    assert hass.states.get("switch.wallbox").state == "on"


async def test_two_cars_shared_charger_conflict(hass: HomeAssistant) -> None:
    now = dt_util.now()
    register_core_services(hass, events=[])
    await async_setup_base_entities(hass, now=now)
    hass.states.async_set("device_tracker.car_b", "home")
    hass.states.async_set("binary_sensor.car_b_plugged", "on")
    entry_a = MockConfigEntry(domain=DOMAIN, title="Car A", data=BASE_CONFIG, entry_id="a")
    data_b = {
        **BASE_CONFIG,
        "car_name": "Car B",
        "soc_sensor": "sensor.car_b_soc",
        "location_entity": "device_tracker.car_b",
        "connection_sensor": "binary_sensor.car_b_plugged",
        "calendar_keyword": "Car B",
    }
    entry_b = MockConfigEntry(domain=DOMAIN, title="Car B", data=data_b, entry_id="b")
    entry_a.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry_a.entry_id)
    await hass.async_block_till_done()
    entry_b.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry_b.entry_id)
    await hass.async_block_till_done()
    coord_a = hass.data[DOMAIN]["coordinators"][entry_a.entry_id]
    coord_b = hass.data[DOMAIN]["coordinators"][entry_b.entry_id]
    await coord_a.async_refresh()
    await coord_b.async_refresh()
    assert coord_a.data.mode == "charger_conflict"
    assert coord_b.data.mode == "charger_conflict"


async def test_charge_limit_lower_than_calendar_target(hass: HomeAssistant) -> None:
    data = {**BASE_CONFIG, "car_charge_limit_entity": "sensor.car_limit"}
    entry, coordinator, calls, now = await _entry(hass, data=data, events=[], soc=40)
    hass.states.async_set("sensor.car_limit", "70")
    coordinator._calendar_target = CalendarTarget(
        90, now + timedelta(hours=10), "Car A 90%", None, "idle", True, True
    )
    coordinator._calendar_fetched_at = dt_util.now()
    coordinator._force_calendar = False
    await coordinator.async_refresh()
    assert coordinator.data.charge_limit_warning is True
    assert coordinator.data.target_soc == 70


async def test_boost_and_failsafe_missing_prices(hass: HomeAssistant) -> None:
    entry, coordinator, calls, now = await _entry(hass, events=[], soc=40)
    coordinator.settings.boost_enabled = True
    await coordinator.async_refresh()
    assert coordinator.data.mode == "boost"

    coordinator.settings.boost_enabled = False
    hass.states.async_set("sensor.zonneplan_price", "unknown")
    hass.states.async_set("sensor.car_a_soc", "78")
    coordinator._calendar_target = CalendarTarget(
        80, dt_util.now() + timedelta(hours=5), "Car A 80%", None, "idle", True, True
    )
    coordinator._calendar_fetched_at = dt_util.now()
    coordinator._force_calendar = False
    await coordinator.async_refresh()
    assert coordinator.data.mode == "failsafe"
    assert coordinator.data.failsafe_reason == "missing_prices"


async def test_preconditioning_before_event_end(hass: HomeAssistant) -> None:
    data = {**BASE_CONFIG, "precondition_entity": "switch.cabin"}
    from tests.conftest import async_add_fake_entities

    entry, coordinator, calls, now = await _entry(hass, data=data, events=[], soc=80)
    await async_add_fake_entities(hass, extra_switches=["switch.cabin"])
    coordinator.settings.preconditioning_enabled = True
    coordinator._calendar_target = CalendarTarget(
        80, dt_util.now() + timedelta(minutes=10), "Car A 80%", None, "idle", True, True
    )
    coordinator._calendar_fetched_at = dt_util.now()
    coordinator._force_calendar = False
    await coordinator.async_refresh()
    assert coordinator.data.mode == "preconditioning"
    assert hass.states.get("switch.wallbox").state == "on"
    assert hass.states.get("switch.cabin").state == "on"
    assert float(hass.states.get("number.wallbox_current").state) == 6.0


def _pin_calendar(coordinator, *, target_soc, minutes, summary="Car A 90%"):
    coordinator._calendar_target = CalendarTarget(
        target_soc,
        dt_util.now() + timedelta(minutes=minutes),
        summary,
        None,
        "idle",
        True,
        True,
    )
    coordinator._calendar_fetched_at = dt_util.now()
    coordinator._force_calendar = False


async def test_preconditioning_after_target_reached_uses_min_current(hass: HomeAssistant) -> None:
    data = {**BASE_CONFIG, "precondition_entity": "switch.cabin"}
    from tests.conftest import async_add_fake_entities

    entry, coordinator, calls, now = await _entry(hass, data=data, events=[], soc=90)
    await async_add_fake_entities(hass, extra_switches=["switch.cabin"])
    coordinator.settings.preconditioning_enabled = True
    _pin_calendar(coordinator, target_soc=90, minutes=180)
    await coordinator.async_refresh()
    assert coordinator.data.mode == "target_reached"
    assert hass.states.get("switch.wallbox").state == "off"

    _pin_calendar(coordinator, target_soc=90, minutes=10)
    await coordinator.async_refresh()
    assert coordinator.data.mode == "preconditioning"
    assert hass.states.get("switch.wallbox").state == "on"
    assert float(hass.states.get("number.wallbox_current").state) == 6.0
    assert hass.states.get("switch.cabin").state == "on"

    coordinator._calendar_target = CalendarTarget(None, None, None, None, "idle", False, False)
    coordinator._calendar_fetched_at = dt_util.now()
    coordinator._force_calendar = False
    await coordinator.async_refresh()
    assert hass.states.get("switch.wallbox").state == "off"
    assert hass.states.get("switch.cabin").state == "off"


async def test_preconditioning_below_target_in_window_keeps_charger_on(
    hass: HomeAssistant,
) -> None:
    # Deadline inside the lead-time window: the only usable hourly slot is now, so
    # the planner may charge the last percent. Wall power must still be available.
    entry, coordinator, calls, now = await _entry(
        hass,
        events=[],
        soc=89,
        prices=[0.50, 0.05, 0.06, 0.07, 0.08, 0.09, 0.10, 0.11],
    )
    coordinator.settings.preconditioning_enabled = True
    _pin_calendar(coordinator, target_soc=90, minutes=15)
    await coordinator.async_refresh()
    assert coordinator.data.mode in {"preconditioning", "dynamic_planned", "failsafe"}
    assert hass.states.get("switch.wallbox").state == "on"
    if coordinator.data.mode == "preconditioning":
        assert float(hass.states.get("number.wallbox_current").state) == 6.0
    else:
        assert coordinator.data.preconditioning is True


async def test_preconditioning_outside_planned_slot_before_window_stays_idle(
    hass: HomeAssistant,
) -> None:
    entry, coordinator, calls, now = await _entry(
        hass,
        events=[],
        soc=70,
        prices=[0.50, 0.05, 0.06, 0.07, 0.08, 0.09, 0.10, 0.11],
    )
    coordinator.settings.preconditioning_enabled = True
    _pin_calendar(coordinator, target_soc=80, minutes=6 * 60)
    await coordinator.async_refresh()
    assert coordinator.data.mode == "idle"
    assert hass.states.get("switch.wallbox").state == "off"


async def test_preconditioning_unplugged_does_nothing(hass: HomeAssistant) -> None:
    data = {**BASE_CONFIG, "precondition_entity": "switch.cabin"}
    from tests.conftest import async_add_fake_entities

    entry, coordinator, calls, now = await _entry(
        hass, data=data, events=[], soc=90, plugged="off"
    )
    await async_add_fake_entities(hass, extra_switches=["switch.cabin"])
    coordinator.settings.preconditioning_enabled = True
    _pin_calendar(coordinator, target_soc=90, minutes=10)
    await coordinator.async_refresh()
    assert coordinator.data.mode == "unplugged"
    assert hass.states.get("switch.wallbox").state == "off"
    assert hass.states.get("switch.cabin").state == "off"


async def test_preconditioning_solar_below_threshold_turns_charger_on(hass: HomeAssistant) -> None:
    entry, coordinator, calls, now = await _entry(hass, events=[], soc=90)
    coordinator.settings.preconditioning_enabled = True
    coordinator.settings.solar_enabled = True
    hass.states.async_set("sensor.p1_net", "400", {"unit_of_measurement": "W"})
    _pin_calendar(coordinator, target_soc=90, minutes=10)
    await coordinator.async_refresh()
    assert coordinator.data.mode == "preconditioning"
    assert hass.states.get("switch.wallbox").state == "on"
    assert float(hass.states.get("number.wallbox_current").state) == 6.0


async def test_preconditioning_requires_shared_charger_ownership(hass: HomeAssistant) -> None:
    now = dt_util.now()
    register_core_services(hass, events=[])
    await async_setup_base_entities(hass, now=now, soc=90)
    hass.states.async_set("device_tracker.car_b", "not_home")
    hass.states.async_set("binary_sensor.car_b_plugged", "off")
    entry_a = MockConfigEntry(domain=DOMAIN, title="Car A", data=BASE_CONFIG, entry_id="a")
    data_b = {
        **BASE_CONFIG,
        "car_name": "Car B",
        "soc_sensor": "sensor.car_b_soc",
        "location_entity": "device_tracker.car_b",
        "connection_sensor": "binary_sensor.car_b_plugged",
        "calendar_keyword": "Car B",
    }
    entry_b = MockConfigEntry(domain=DOMAIN, title="Car B", data=data_b, entry_id="b")
    entry_a.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry_a.entry_id)
    await hass.async_block_till_done()
    entry_b.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry_b.entry_id)
    await hass.async_block_till_done()
    coord_a = hass.data[DOMAIN]["coordinators"][entry_a.entry_id]
    coord_b = hass.data[DOMAIN]["coordinators"][entry_b.entry_id]
    coord_a.settings.preconditioning_enabled = True
    coord_b.settings.preconditioning_enabled = True
    _pin_calendar(coord_a, target_soc=90, minutes=10, summary="Car A 90%")
    _pin_calendar(coord_b, target_soc=90, minutes=10, summary="Car B 90%")
    await coord_a.async_refresh()
    await coord_b.async_refresh()
    assert coord_a.data.mode == "preconditioning"
    assert hass.states.get("switch.wallbox").state == "on"
    assert float(hass.states.get("number.wallbox_current").state) == 6.0

    hass.states.async_set("device_tracker.car_b", "home")
    hass.states.async_set("binary_sensor.car_b_plugged", "on")
    await coord_b.async_refresh()
    await coord_a.async_refresh()
    assert coord_a.data.mode == "charger_conflict"
    assert coord_b.data.mode == "charger_conflict"


def _pin_top_off_target(coordinator, *, target_soc, hours, summary):
    coordinator._calendar_target = CalendarTarget(
        target_soc,
        dt_util.now() + timedelta(hours=hours),
        summary,
        None,
        "idle",
        True,
        True,
    )
    coordinator._calendar_fetched_at = dt_util.now()
    coordinator._force_calendar = False


async def test_delayed_top_off_holds_until_window(hass: HomeAssistant) -> None:
    data = {
        **BASE_CONFIG,
        "top_off_hold_soc": 80,
        "top_off_ready_before_minutes": 30,
        "top_off_min_lead_minutes": 45,
    }
    entry, coordinator, calls, now = await _entry(hass, data=data, events=[], soc=80)
    coordinator.settings.delayed_top_off_enabled = True
    _pin_top_off_target(coordinator, target_soc=100, hours=8, summary="Car A 100%")
    await coordinator.async_refresh()
    assert coordinator.data.mode == "holding"
    assert hass.states.get("switch.wallbox").state == "off"
    mode = hass.states.get("sensor.car_a_charging_mode")
    assert mode is not None
    assert mode.attributes.get("top_off_start")
    assert coordinator.data.target_soc == 100


async def test_delayed_top_off_charges_in_window(hass: HomeAssistant) -> None:
    data = {
        **BASE_CONFIG,
        "top_off_hold_soc": 80,
        "top_off_ready_before_minutes": 30,
        "top_off_min_lead_minutes": 180,
    }
    entry, coordinator, calls, now = await _entry(
        hass,
        data=data,
        events=[],
        soc=80,
        prices=[0.05, 0.40, 0.30, 0.50, 0.45, 0.20],
    )
    coordinator.settings.delayed_top_off_enabled = True
    _pin_top_off_target(coordinator, target_soc=100, hours=2, summary="Car A 100%")
    await coordinator.async_refresh()
    assert coordinator.data.mode == "top_off"
    assert hass.states.get("switch.wallbox").state == "on"
    assert coordinator.data.target_soc == 100


async def test_delayed_top_off_failsafe_uses_full_target(hass: HomeAssistant) -> None:
    data = {**BASE_CONFIG, "top_off_hold_soc": 80, "top_off_min_lead_minutes": 45}
    entry, coordinator, calls, now = await _entry(hass, data=data, events=[], soc=50)
    coordinator.settings.delayed_top_off_enabled = True
    coordinator._calendar_target = CalendarTarget(
        100, dt_util.now() + timedelta(minutes=40), "Car A 100%", None, "idle", True, True
    )
    coordinator._calendar_fetched_at = dt_util.now()
    coordinator._force_calendar = False
    await coordinator.async_refresh()
    assert coordinator.data.mode == "failsafe"
    assert hass.states.get("switch.wallbox").state == "on"


async def test_delayed_top_off_ignored_when_target_at_or_below_hold(hass: HomeAssistant) -> None:
    data = {**BASE_CONFIG, "top_off_hold_soc": 80}
    entry, coordinator, calls, now = await _entry(hass, data=data, events=[], soc=70)
    coordinator.settings.delayed_top_off_enabled = True
    _pin_top_off_target(coordinator, target_soc=80, hours=8, summary="Car A 80%")
    await coordinator.async_refresh()
    assert coordinator.data.mode != "holding"
    assert coordinator.data.target_soc == 80


async def test_delayed_top_off_off_keeps_existing_behaviour(hass: HomeAssistant) -> None:
    data = {**BASE_CONFIG, "top_off_hold_soc": 80}
    entry, coordinator, calls, now = await _entry(hass, data=data, events=[], soc=80)
    coordinator.settings.delayed_top_off_enabled = False
    _pin_top_off_target(coordinator, target_soc=100, hours=8, summary="Car A 100%")
    await coordinator.async_refresh()
    assert coordinator.data.mode != "holding"
    assert coordinator.data.target_soc == 100
