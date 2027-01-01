"""Round-6 regressions for per-event preconditioning."""

from datetime import timedelta

from tests.conftest import async_add_fake_entities
from tests.test_review_repros_pass1 import CHEAP, T0, cyc, ev, make, setup


async def _two_event_precon(hass, freezer):
    freezer.move_to(T0)
    events = [
        ev(T0 + timedelta(minutes=20), 80, uid="event-1"),
        ev(
            T0 + timedelta(minutes=50),
            80,
            start=T0 + timedelta(minutes=30),
            uid="event-2",
        ),
    ]
    entry, _ = await make(
        hass,
        events,
        {"precondition_entity": "climate.car"},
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


async def test_second_event_starts_precon_after_car_timer(hass, freezer):
    entry, coordinator = await _two_event_precon(hass, freezer)
    hass.states.async_set("climate.car", "off", {"hvac_modes": ["off", "heat"]})
    freezer.tick(timedelta(minutes=22))
    await cyc(hass, coordinator, 2)
    assert coordinator._precondition.started_by_us is False
    freezer.tick(timedelta(minutes=10))
    await cyc(hass, coordinator, 2)
    assert hass.states.get("climate.car").state == "heat"
    assert coordinator._precondition.started_by_us is True


async def test_second_event_resets_failsafe_while_climate_stays_on(hass, freezer):
    entry, coordinator = await _two_event_precon(hass, freezer)
    first_started = coordinator._precondition.started_at
    assert first_started is not None
    freezer.tick(timedelta(minutes=32))
    await cyc(hass, coordinator, 2)
    assert hass.states.get("climate.car").state == "heat"
    # Event 1's 35-minute fail-safe must not turn climate off in event 2's window.
    freezer.tick(timedelta(minutes=5))
    await cyc(hass, coordinator, 2)
    assert hass.states.get("climate.car").state == "heat"
    assert coordinator._precondition.started_by_us is True
    assert coordinator._precondition.started_at > first_started
    # Event 2's own fail-safe still applies 35 minutes after that window started.
    freezer.tick(timedelta(minutes=30))
    await cyc(hass, coordinator, 2)
    assert hass.states.get("climate.car").state == "off"
    assert coordinator._precondition.started_by_us is False
