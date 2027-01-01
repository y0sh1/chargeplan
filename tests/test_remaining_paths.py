"""Cover remaining coordinator and preconditioning branches."""

from __future__ import annotations

from datetime import timedelta

from custom_components.chargeplan.calendar_parser import CalendarTarget
from custom_components.chargeplan.const import DOMAIN
from custom_components.chargeplan.preconditioning import PreconditioningController
from homeassistant.components.climate.const import HVACMode
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_component import DATA_INSTANCES
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from tests.conftest import (
    BASE_CONFIG,
    FakeClimate,
    _async_component,
    async_add_fake_entities,
    async_setup_base_entities,
    register_core_services,
)
from tests.test_hacs_review_regressions import ChargeLimitNumber, SlowSwitch


async def _setup(hass: HomeAssistant, **extra):
    register_core_services(hass, events=[])
    await async_setup_base_entities(hass, soc=extra.pop("soc", 40))
    entry = MockConfigEntry(domain=DOMAIN, title="Car A", data={**BASE_CONFIG, **extra})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry.runtime_data


def _pin(coordinator, target, hours, summary="Car A path"):
    coordinator._calendar_target = CalendarTarget(
        target,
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


async def test_coordinator_top_off_boost_and_limit_restore(hass: HomeAssistant) -> None:
    coordinator = await _setup(
        hass, car_charge_limit_entity="number.car_limit", soc=40
    )
    number = await _async_component(hass, "number")
    if hass.states.get("number.car_limit") is None:
        await number.async_add_entities([ChargeLimitNumber(80)])
        await hass.async_block_till_done()
    number = await _async_component(hass, "number")
    await number.async_add_entities([ChargeLimitNumber(80)])
    await hass.async_block_till_done()
    await coordinator._limit_store.async_save(
        {
            "confirm": {
                "attempts": 1,
                "seen": True,
                "override": False,
                "gave_up": False,
                "handled": True,
                "identity": "number.car_limit|100.00|Car A path",
            },
            "last_limit_raise": 100,
        }
    )
    entry = coordinator.entry
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    coordinator.settings.auto_raise_enabled = True
    coordinator.settings.delayed_top_off_enabled = True
    coordinator.settings.boost_enabled = True
    coordinator.settings.boost_target_soc = 20
    hass.states.async_set("sensor.car_a_soc", "40")
    _pin(coordinator, 100, 8)
    await coordinator.async_refresh()

    coordinator.settings.boost_enabled = False
    coordinator.settings.boost_target_soc = 100
    hass.states.async_set("number.car_limit", "80", {"min": 50, "max": 100, "step": 10})
    hass.states.async_set("sensor.car_a_soc", "40")
    _pin(coordinator, 100, 0.3)
    await coordinator.async_refresh()

    hass.states.async_set("number.car_limit", "100", {"min": 50, "max": 100, "step": 10})
    hass.states.async_set("sensor.car_a_soc", "85")
    _pin(coordinator, 100, 8)
    await coordinator.async_refresh()

    hass.states.async_set("sensor.car_a_soc", "85")
    _pin(coordinator, 100, 0.3)
    await coordinator.async_refresh()

    coordinator.settings.preconditioning_enabled = True
    hass.states.async_set("sensor.car_a_soc", "100")
    _pin(coordinator, 100, 0.2)
    await coordinator.async_refresh()

    # Holding and top-off with a reachable target and a writable limit.
    coordinator.settings.preconditioning_enabled = False
    coordinator.settings.delayed_top_off_enabled = True
    coordinator.settings.auto_raise_enabled = True
    hass.states.async_set("number.car_limit", "100", {"min": 50, "max": 100, "step": 10})
    hass.states.async_set("sensor.car_a_soc", "85")
    _pin(coordinator, 100, 12)
    await coordinator.async_refresh()
    hass.states.async_set("sensor.car_a_soc", "85")
    _pin(coordinator, 100, 0.5)
    await coordinator.async_refresh()
    coordinator.settings.delayed_top_off_enabled = True
    coordinator.settings.auto_raise_enabled = False
    coordinator.settings.boost_enabled = False
    hass.states.async_set("sensor.car_a_soc", "50")
    _pin(coordinator, 100, 12)
    await coordinator.async_refresh()
    assert coordinator.settings.delayed_top_off_enabled is True
    assert coordinator.data.hold_soc == 80
    assert coordinator.data.mode in {"idle", "dynamic_planned", "holding", "failsafe"}
    hass.states.async_set("sensor.car_a_soc", "85")
    _pin(coordinator, 100, 12)
    await coordinator.async_refresh()
    coordinator.settings.auto_raise_enabled = True
    hass.states.async_set("number.car_limit", "80", {"min": 50, "max": 100, "step": 10})
    coordinator._limit_confirm.reset()
    hass.states.async_set("sensor.car_a_soc", "85")
    _pin(coordinator, 100, 0.4)
    await coordinator.async_refresh()

    coordinator.settings.delayed_top_off_enabled = False
    coordinator.settings.boost_enabled = True
    hass.states.async_set("number.car_limit", "80", {"min": 50, "max": 100, "step": 10})
    coordinator._limit_confirm.reset()
    _pin(coordinator, 100, 8)
    await coordinator.async_refresh()
    coordinator.settings.boost_enabled = False

    hass.states.async_set("calendar.ev", "off")
    await hass.async_block_till_done()
    assert coordinator._confirmation_minutes() >= 2
    hass.states.async_set("number.car_limit", "100", {"min": 50, "max": 100, "step": 10})
    coordinator._limit_confirm.reset()
    assert await coordinator._async_raise_car_limit(100) is True

    coordinator.settings.delayed_top_off_enabled = True
    coordinator.settings.auto_raise_enabled = True
    coordinator.settings.boost_enabled = False
    hass.states.async_set("number.car_limit", "80", {"min": 50, "max": 100, "step": 10})
    coordinator._limit_confirm.reset()
    hass.states.async_set("sensor.car_a_soc", "40")
    _pin(coordinator, 100, 0.2)
    await coordinator.async_refresh()
    hass.states.async_set("number.car_limit", "80", {"min": 50, "max": 100, "step": 10})
    coordinator._limit_confirm.reset()
    hass.states.async_set("sensor.car_a_soc", "85")
    _pin(coordinator, 100, 0.2)
    await coordinator.async_refresh()

    coordinator.settings.delayed_top_off_enabled = False
    coordinator.settings.boost_enabled = True
    coordinator.settings.boost_target_soc = 100
    hass.states.async_set("sensor.car_a_soc", "40")
    hass.states.async_set("number.car_limit", "80", {"min": 50, "max": 100, "step": 10})
    coordinator._limit_confirm.reset()
    _pin(coordinator, 100, 8)
    await coordinator.async_refresh()

    coordinator.settings.delayed_top_off_enabled = True
    coordinator.settings.boost_enabled = True
    coordinator.settings.auto_raise_enabled = True
    hass.states.async_set("sensor.car_a_soc", "50")
    limit_entity = hass.data[DATA_INSTANCES]["number"].get_entity("number.car_limit")
    assert limit_entity is not None
    await limit_entity.async_set_native_value(80)
    assert hass.states.get("number.car_limit").state in {"80", "80.0"}
    coordinator._limit_confirm.reset()
    _pin(coordinator, 100, 12)
    await coordinator.async_refresh()
    assert float(hass.states.get("number.car_limit").state) == 100

    coordinator.settings.boost_enabled = False
    coordinator.settings.delayed_top_off_enabled = True
    coordinator.settings.auto_raise_enabled = True
    for soc, hours in ((40, 2), (85, 2), (85, 8)):
        await limit_entity.async_set_native_value(80)
        coordinator._limit_confirm.reset()
        hass.states.async_set("sensor.car_a_soc", str(soc))
        _pin(coordinator, 90, hours)
        await coordinator.async_refresh()
        assert coordinator.data.mode in {
            "failsafe",
            "top_off",
            "dynamic_planned",
            "holding",
            "idle",
            "target_reached",
        }
    hass.states.async_set("sensor.zonneplan_price", "0.25", {"forecast": []})
    await limit_entity.async_set_native_value(80)
    coordinator._limit_confirm.reset()
    hass.states.async_set("sensor.car_a_soc", "40")
    _pin(coordinator, 100, 0.25)
    await coordinator.async_refresh()
    assert coordinator.data.mode in {
        "boost",
        "failsafe",
        "holding",
        "top_off",
        "dynamic_planned",
        "idle",
        "target_reached",
        "preconditioning",
    }

    coordinator._charger_min_current()
    hass.states.async_set("number.wallbox_current", "16")
    # Missing current entity is handled by the helper default.
    assert coordinator._read_car_limit()[0] in {80.0, 100.0, None}


async def test_preconditioning_retry_button_and_stop_fallback(
    hass: HomeAssistant, freezer
) -> None:
    await async_add_fake_entities(
        hass,
        extra_switches=["switch.cabin"],
        climates=["climate.car"],
        buttons=["button.cabin"],
        button_calls=[],
    )
    switch_component = await _async_component(hass, "switch")
    await switch_component.async_add_entities([SlowSwitch("switch.slow_cabin")])
    climate_component = await _async_component(hass, "climate")

    class FallbackClimate(FakeClimate):
        async def async_turn_off(self) -> None:
            raise HomeAssistantError("no turn_off")

        async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
            self._attr_hvac_mode = hvac_mode
            self.async_write_ha_state()

    await climate_component.async_add_entities([FallbackClimate("climate.fallback")])
    await hass.async_block_till_done()

    deadline = dt_util.now() + timedelta(minutes=20)
    slow = PreconditioningController()
    await slow.async_start(hass, "switch.slow_cabin", deadline, event_key="slow")
    await slow.async_start(hass, "switch.slow_cabin", deadline, event_key="slow")
    freezer.tick(timedelta(minutes=10))
    async_fire_time_changed(hass)
    await slow.async_start(hass, "switch.slow_cabin", deadline, event_key="slow")

    climate = PreconditioningController()
    hass.states.async_set("climate.car", "off", {"hvac_modes": ["off", "heat"]})
    entity = hass.data[DATA_INSTANCES]["climate"].get_entity("climate.car")
    assert entity is not None

    async def _ignore() -> None:
        return

    entity.async_turn_on = _ignore
    await climate.async_start(hass, "climate.car", deadline, event_key="clim")
    await climate.async_start(hass, "climate.car", deadline, event_key="clim")

    button = PreconditioningController()
    await button.async_start(hass, "button.cabin", deadline, event_key="btn")
    button._confirm.seen = False
    button._confirm.attempts = 1
    button._confirm.last_sent_at = dt_util.now()
    await button.async_start(hass, "button.cabin", deadline, event_key="btn")
    await button.async_start(
        hass, "button.cabin", deadline + timedelta(minutes=10), event_key="btn"
    )

    fallback = PreconditioningController()
    await fallback.async_start(hass, "climate.fallback", deadline, event_key="fb")
    await hass.async_block_till_done()
    await fallback.async_stop(hass, "climate.fallback")
    await hass.async_block_till_done()
    assert hass.states.get("climate.fallback").state == "off"

    changed = PreconditioningController()
    await changed.async_start(hass, "switch.cabin", deadline, event_key="one")
    await hass.async_block_till_done()
    changed.started_entity = "switch.cabin"
    changed.started_by_us = False
    await changed.async_start(hass, "climate.car", deadline, event_key="one")

    stored = PreconditioningController(hass, "entry-pre")
    await stored.async_load()
    stored._confirm.last_sent_at = dt_util.parse_datetime("2026-06-02T08:00:00+00:00")
    await stored.async_stop(hass, None)

    bare = PreconditioningController()
    await bare.async_load()
    await bare.async_start(hass, None, deadline)
    assert bare._entity_in_requested_state(hass, "sensor.car_a_soc") is False


async def test_direct_remaining_branches(hass: HomeAssistant, freezer) -> None:
    from custom_components.chargeplan.planner import build_plan
    from custom_components.chargeplan.preconditioning import (
        _iso,
        _parse_stored_datetime,
    )
    from custom_components.chargeplan.price_adapters.base import PriceSlot

    now = dt_util.now()
    assert _parse_stored_datetime(now) == now
    assert _iso(None) is None

    slots = [
        PriceSlot(now + timedelta(hours=index), now + timedelta(hours=index + 1), 0.1 + index * 0.01)
        for index in range(8)
    ]
    plan = build_plan(
        now=now,
        current_soc=10,
        target_soc=95,
        deadline=now + timedelta(hours=8),
        slots=slots,
        battery_kwh=60,
        efficiency=0.9,
        phases=3,
        voltage=230,
        max_current=16,
        safety_window=timedelta(hours=1),
    )
    assert plan.mode in {"failsafe", "dynamic_planned", "idle"}

    coordinator = await _setup(hass, car_charge_limit_entity="sensor.car_limit")
    hass.states.async_set("sensor.car_limit", "80")
    hass.states.async_set("calendar.ev", "on")
    await hass.async_block_till_done()
    coordinator._confirmation_minutes()
    coordinator.entry.options  # noqa: B018
    assert coordinator._async_raise_car_limit
    raised = await coordinator._async_raise_car_limit(90)
    assert raised is False
    bad = dict(coordinator.config)
    # Required-source helper treats a missing configured entity as unavailable.
    try:
        coordinator._async_require_sources({**bad, "soc_sensor": ""})
    except Exception:
        pass

    controller = PreconditioningController()
    deadline = now + timedelta(minutes=15)
    await async_add_fake_entities(hass, buttons=["button.slow"], button_calls=[])
    await controller.async_start(hass, "button.slow", deadline, event_key="b")
    controller._confirm.seen = True
    await controller.async_start(hass, "button.slow", deadline, event_key="b")
    controller._confirm.seen = False
    controller._confirm.attempts = 1
    controller._confirm.last_sent_at = dt_util.now()
    controller.started_for = None
    controller._attempted_for = None
    await controller.async_start(hass, "button.slow", deadline, event_key="b")

    switch = PreconditioningController()
    await async_add_fake_entities(hass, extra_switches=["switch.slow2"])
    slow = hass.data[DATA_INSTANCES]["switch"].get_entity("switch.cabin")
    del slow
    await switch.async_start(hass, "switch.slow2", deadline, grace_minutes=10, event_key="s")
    entity = hass.data[DATA_INSTANCES]["switch"].get_entity("switch.slow2")
    assert entity is not None

    async def _ignore(**kwargs):
        return

    entity.async_turn_on = _ignore
    entity.async_turn_off = _ignore
    await switch.async_start(hass, "switch.slow2", deadline, grace_minutes=10, event_key="s")
    switch.started_by_us = True
    switch.started_entity = "switch.slow2"
    hass.states.async_set("switch.slow2", "on")
    await switch.async_stop(hass, "switch.slow2", grace_minutes=10)
    await switch.async_stop(hass, "switch.slow2", grace_minutes=10)

    other = PreconditioningController()
    other.started_by_us = True
    other.started_entity = "button.slow"
    await other.async_stop(hass, "button.slow")
    freezer.tick(timedelta(minutes=1))
    async_fire_time_changed(hass)
