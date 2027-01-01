"""Preconditioning stays on after the window; fail-safe stops it later."""

from datetime import timedelta

from tests.conftest import async_add_fake_entities
from tests.test_review_repros_pass1 import CHEAP, T0, cyc, ev, make, on, setup


async def _ready(hass, freezer, *, lead_end_minutes=20, options=None):
    freezer.move_to(T0)
    cfg = {"precondition_entity": "climate.car", **(options or {})}
    entry, _ = await make(
        hass,
        [ev(T0 + timedelta(minutes=lead_end_minutes), 80)],
        cfg,
        prices=CHEAP,
        soc=85,
    )
    await async_add_fake_entities(hass, climates=["climate.car"])
    coordinator = await setup(hass, entry)
    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": "switch.car_a_preconditioning_enabled"},
        blocking=True,
    )
    await cyc(hass, coordinator, 2)
    assert hass.states.get("climate.car").state == "heat"
    return entry, coordinator


async def test_no_turn_off_at_window_end(hass, freezer):
    entry, coordinator = await _ready(hass, freezer)
    freezer.tick(timedelta(minutes=21))
    await cyc(hass, coordinator, 2)
    assert hass.states.get("climate.car").state == "heat"
    assert coordinator._precondition.started_by_us


async def test_failsafe_turns_off_at_35_minutes_if_still_owned(hass, freezer):
    entry, coordinator = await _ready(hass, freezer)
    freezer.tick(timedelta(minutes=35))
    await cyc(hass, coordinator, 2)
    assert hass.states.get("climate.car").state == "off"
    assert coordinator._precondition.started_by_us is False


async def test_car_timer_off_clears_ownership_without_command(hass, freezer):
    entry, coordinator = await _ready(hass, freezer)
    calls = []
    hass.bus.async_listen(
        "call_service",
        lambda event: calls.append(event.data)
        if event.data.get("domain") == "climate" and event.data.get("service") == "turn_off"
        else None,
    )
    hass.states.async_set("climate.car", "off", {"hvac_modes": ["off", "heat"]})
    freezer.tick(timedelta(minutes=30))
    await cyc(hass, coordinator, 2)
    assert calls == []
    assert coordinator._precondition.started_by_us is False
    assert hass.states.get("climate.car").state == "off"


async def test_manual_override_is_respected(hass, freezer):
    entry, coordinator = await _ready(hass, freezer)
    await hass.services.async_call(
        "climate", "turn_off", {"entity_id": "climate.car"}, blocking=True
    )
    await cyc(hass, coordinator, 2)
    freezer.tick(timedelta(minutes=10))
    await cyc(hass, coordinator, 2)
    assert hass.states.get("climate.car").state == "off"
    assert coordinator._precondition.started_by_us is False


async def test_charging_continues_during_preconditioning(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(
        hass,
        [ev(T0 + timedelta(minutes=15), 90)],
        {"precondition_entity": "climate.car"},
        prices=CHEAP,
        soc=40,
    )
    await async_add_fake_entities(hass, climates=["climate.car"])
    coordinator = await setup(hass, entry)
    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": "switch.car_a_preconditioning_enabled"},
        blocking=True,
    )
    await cyc(hass, coordinator, 2)
    assert hass.states.get("climate.car").state == "heat"
    assert on(hass) == "on"
    assert coordinator.snapshot.charging is True
    assert float(hass.states.get("number.wallbox_current").state) == 16


async def test_option_change_shortens_failsafe(hass, freezer):
    entry, coordinator = await _ready(
        hass, freezer, options={"precondition_max_minutes": 10}
    )
    freezer.tick(timedelta(minutes=10))
    await cyc(hass, coordinator, 2)
    assert hass.states.get("climate.car").state == "off"


async def test_new_event_starts_after_failsafe(hass, freezer):
    from custom_components.chargeplan.preconditioning import PreconditioningController

    freezer.move_to(T0)
    await async_add_fake_entities(hass, climates=["climate.car"])
    controller = PreconditioningController(hass, "entry")
    await controller.async_start(hass, "climate.car", T0, event_key="event-a")
    controller.started_at = T0 - timedelta(minutes=40)
    await controller.async_maintain(hass, "climate.car", 35)
    assert hass.states.get("climate.car").state == "off"
    await controller.async_start(hass, "climate.car", T0, event_key="event-b")
    assert hass.states.get("climate.car").state == "heat"


async def test_restart_keeps_precondition_start_timestamp(hass, freezer):
    entry, coordinator = await _ready(hass, freezer)
    started = coordinator._precondition.started_at
    assert started is not None
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    restored = entry.runtime_data
    assert restored._precondition.started_at == started
    assert hass.states.get("climate.car").state == "heat"
