"""Stale SoC is never estimated; only a fresh reading ends a session."""

from datetime import timedelta

from tests.test_review_repros_pass1 import T0, add_limit, cyc, ev, make, on, setup


async def test_stale_soc_does_not_stop_on_estimate(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=10))], prices=[0.1] * 30, soc=75)
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator)
    assert on(hass) == "on"
    hass.states.async_set("sensor.car_a_soc", "unavailable")
    hass.states.async_set("sensor.wallbox_power", "11000", {"unit_of_measurement": "W"})
    freezer.tick(timedelta(hours=2))
    await cyc(hass, coordinator)
    assert on(hass) == "on"
    assert coordinator.snapshot.mode != "target_reached"
    assert coordinator.snapshot.soc == 75
    assert coordinator.snapshot.soc_stale is True


async def test_fresh_soc_at_target_stops(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=10))], prices=[0.1] * 30, soc=75)
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator)
    assert on(hass) == "on"
    hass.states.async_set("sensor.car_a_soc", "unavailable")
    freezer.tick(timedelta(minutes=30))
    await cyc(hass, coordinator)
    assert on(hass) == "on"
    hass.states.async_set("sensor.car_a_soc", "80", {"unit_of_measurement": "%"})
    await cyc(hass, coordinator, 2)
    assert on(hass) == "off"
    assert coordinator.snapshot.mode == "target_reached"
    assert coordinator.snapshot.soc_stale is False


async def test_stale_soc_does_not_block_failsafe(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(
        hass,
        [ev(T0 + timedelta(hours=1))],
        prices=[0.3] * 30,
        soc=40,
    )
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator)
    hass.states.async_set("sensor.car_a_soc", "unavailable")
    await cyc(hass, coordinator, 2)
    assert coordinator.snapshot.mode == "failsafe"
    assert on(hass) == "on"
    assert coordinator.snapshot.soc == 40
    assert coordinator.snapshot.soc_stale is True


async def test_stale_soc_still_sets_car_limit_to_target(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(
        hass,
        [ev(T0 + timedelta(hours=10), 80)],
        {"car_charge_limit_entity": "number.car_limit"},
        prices=[0.1] * 30,
        soc=75,
    )
    await add_limit(hass, 70)
    coordinator = await setup(hass, entry)
    coordinator.settings.auto_raise_enabled = True
    await cyc(hass, coordinator, 2)
    hass.states.async_set("sensor.car_a_soc", "unavailable")
    await cyc(hass, coordinator, 2)
    assert float(hass.states.get("number.car_limit").state) == 80
    assert on(hass) == "on"
