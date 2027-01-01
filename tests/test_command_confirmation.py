"""Bounded confirm-and-retry tests for slow cloud entities."""

from __future__ import annotations

from datetime import timedelta

from custom_components.chargeplan.charger_controller import ChargerController
from custom_components.chargeplan.preconditioning import PreconditioningController
from homeassistant.components.climate.const import HVACMode
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from tests.conftest import (
    FakeClimate,
    _async_component,
    async_add_fake_entities,
)
from tests.test_hacs_review_regressions import SaveCounter, SlowClimate, _listen_service

DEADLINE = dt_util.parse_datetime("2026-06-02T08:00:00+00:00")


async def test_slow_car_confirms_within_grace_sends_exactly_one_command(
    hass: HomeAssistant, freezer
) -> None:
    climate_component = await _async_component(hass, "climate")
    entity = SlowClimate("climate.slow_car")
    await climate_component.async_add_entities([entity])
    await hass.async_block_till_done()
    calls = _listen_service(hass, "climate", "turn_on")
    controller = PreconditioningController()
    await controller.async_start(hass, "climate.slow_car", DEADLINE, grace_minutes=10)
    freezer.tick(timedelta(minutes=5))
    async_fire_time_changed(hass)
    entity._attr_hvac_mode = HVACMode.HEAT
    entity.async_write_ha_state()
    await controller.async_start(hass, "climate.slow_car", DEADLINE, grace_minutes=10)
    await hass.async_block_till_done()
    await controller.async_start(hass, "climate.slow_car", DEADLINE, grace_minutes=10)
    assert len(calls) == 1
    assert controller._confirm.seen is True


async def test_car_never_confirms_sends_three_commands_then_warns(
    hass: HomeAssistant, freezer
) -> None:
    climate_component = await _async_component(hass, "climate")
    await climate_component.async_add_entities([SlowClimate("climate.slow_car")])
    await hass.async_block_till_done()
    calls = _listen_service(hass, "climate", "turn_on")
    controller = PreconditioningController()
    await controller.async_start(hass, "climate.slow_car", DEADLINE, grace_minutes=10)
    assert len(calls) == 1
    freezer.tick(timedelta(minutes=10))
    async_fire_time_changed(hass)
    await controller.async_start(hass, "climate.slow_car", DEADLINE, grace_minutes=10)
    assert len(calls) == 2
    freezer.tick(timedelta(minutes=10))
    async_fire_time_changed(hass)
    await controller.async_start(hass, "climate.slow_car", DEADLINE, grace_minutes=10)
    assert len(calls) == 3
    freezer.tick(timedelta(minutes=10))
    async_fire_time_changed(hass)
    await controller.async_start(hass, "climate.slow_car", DEADLINE, grace_minutes=10)
    await hass.async_block_till_done()
    assert len(calls) == 3
    assert controller.unconfirmed is True


async def test_confirmed_then_user_turns_climate_off_does_not_resend(
    hass: HomeAssistant, freezer
) -> None:
    await async_add_fake_entities(hass, climates=["climate.car"])
    calls = _listen_service(hass, "climate", "turn_on")
    controller = PreconditioningController()
    await controller.async_start(hass, "climate.car", DEADLINE, grace_minutes=10)
    await hass.async_block_till_done()
    await controller.async_start(hass, "climate.car", DEADLINE, grace_minutes=10)
    await hass.services.async_call(
        "climate", "turn_off", {"entity_id": "climate.car"}, blocking=True
    )
    freezer.tick(timedelta(minutes=15))
    async_fire_time_changed(hass)
    await controller.async_start(hass, "climate.car", DEADLINE, grace_minutes=10)
    await hass.async_block_till_done()
    assert hass.states.get("climate.car").state == "off"
    assert len(calls) == 1
    assert controller._confirm.override is True


class FlakyClimate(FakeClimate):
    """Climate that fails the first turn-on, then succeeds."""

    def __init__(self, entity_id: str) -> None:
        super().__init__(entity_id)
        self.turn_on_calls = 0

    async def async_turn_on(self) -> None:
        self.turn_on_calls += 1
        if self.turn_on_calls == 1:
            raise HomeAssistantError("temporary")
        await super().async_turn_on()


async def test_start_error_then_success_on_retry(hass: HomeAssistant, freezer) -> None:
    climate_component = await _async_component(hass, "climate")
    entity = FlakyClimate("climate.car")
    await climate_component.async_add_entities([entity])
    await hass.async_block_till_done()
    controller = PreconditioningController()
    await controller.async_start(hass, "climate.car", DEADLINE, grace_minutes=10)
    assert entity.turn_on_calls == 1
    assert hass.states.get("climate.car").state == "off"
    freezer.tick(timedelta(minutes=10))
    async_fire_time_changed(hass)
    await controller.async_start(hass, "climate.car", DEADLINE, grace_minutes=10)
    await hass.async_block_till_done()
    assert entity.turn_on_calls == 2
    assert hass.states.get("climate.car").state == "heat"


async def test_no_storage_writes_on_idle_confirmation_cycles(
    hass: HomeAssistant,
) -> None:
    await async_add_fake_entities(hass, climates=["climate.car"])
    controller = PreconditioningController(hass, "entry-idle")
    await controller.async_load()
    saves = SaveCounter()
    assert controller._store is not None
    saves.attach(controller._store)
    await controller.async_stop(hass, "climate.car")
    await controller.async_stop(hass, "climate.car")
    assert saves.count == 0

    charger = ChargerController(
        hass, {"charger_switch": "switch.wallbox"}, "entry-idle-charger"
    )
    await async_add_fake_entities(hass, charger_on=False)
    await charger.async_load()
    charger_saves = SaveCounter()
    charger_saves.attach(charger._store)
    await charger.async_apply(
        should_charge=False,
        current_a=None,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    after_identity = charger_saves.count
    await charger.async_apply(
        should_charge=False,
        current_a=None,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    assert charger_saves.count == after_identity
