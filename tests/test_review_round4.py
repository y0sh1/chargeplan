"""Round-4 regressions. Each test fails on 79ffea54 and passes after the fix."""

from datetime import timedelta

import pytest

from tests.test_review_new_findings_a import SlowSwitch, slow_entry
from tests.test_review_repros_pass1 import CHEAP, T0, cyc, ev, make, on, setup


@pytest.mark.parametrize(
    "entity_id",
    ["device_tracker.car_a", "binary_sensor.car_a_plugged"],
)
async def test_presence_expiry_still_stops_owned_charger_at_target(hass, freezer, entity_id):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=12))], prices=CHEAP, soc=40)
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator)
    assert on(hass) == "on" and coordinator._charger.started_by_us
    hass.states.async_set(entity_id, "unavailable")
    hass.states.async_set("sensor.car_a_soc", "90", {"unit_of_measurement": "%"})
    freezer.tick(timedelta(minutes=16))
    await cyc(hass, coordinator, 2)
    assert on(hass) == "off"


@pytest.mark.parametrize("power", [None, "0"])
async def test_stale_soc_without_power_does_not_stop_early(hass, freezer, power):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=10))], prices=[0.1] * 30, soc=75)
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator)
    assert on(hass) == "on"
    hass.states.async_set("sensor.car_a_soc", "unavailable")
    if power is None:
        hass.states.async_set("sensor.wallbox_power", "unavailable")
    else:
        hass.states.async_set("sensor.wallbox_power", power, {"unit_of_measurement": "W"})
    # Still charging before a max-power estimate could honestly reach the target.
    freezer.tick(timedelta(minutes=12))
    await cyc(hass, coordinator)
    assert on(hass) == "on"
    assert coordinator.snapshot.mode != "target_reached"
    # Past the point where the old max-power fallback declared target_reached.
    freezer.tick(timedelta(minutes=20))
    await cyc(hass, coordinator)
    assert coordinator.snapshot.mode != "target_reached"


async def test_stale_soc_underreading_power_is_capped(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=10))], prices=[0.1] * 30, soc=75)
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator)
    assert on(hass) == "on"
    hass.states.async_set("sensor.car_a_soc", "unavailable")
    hass.states.async_set("sensor.wallbox_power", "500", {"unit_of_measurement": "W"})
    freezer.tick(timedelta(minutes=20))
    await cyc(hass, coordinator)
    assert on(hass) == "on"
    # 500 W is below the physical minimum charge power, so it is untrusted.
    # Charging continues until a fresh SoC arrives.
    for _ in range(42):
        freezer.tick(timedelta(minutes=10))
        await cyc(hass, coordinator)
    assert on(hass) == "on"
    assert coordinator.snapshot.mode != "target_reached"


async def test_stale_soc_power_above_configured_max_is_capped(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=10))], prices=[0.1] * 30, soc=75)
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator)
    hass.states.async_set("sensor.car_a_soc", "unavailable")
    hass.states.async_set("sensor.wallbox_power", "50000", {"unit_of_measurement": "W"})
    freezer.tick(timedelta(minutes=5))
    await cyc(hass, coordinator)
    assert on(hass) == "on"
    assert coordinator.snapshot.mode != "target_reached"


async def test_remove_entry_retries_slow_charger_until_off(hass, freezer, monkeypatch):
    freezer.move_to(T0)
    entry = await slow_entry(hass)
    await hass.services.async_call(
        "number", "set_value", {"entity_id": "number.wallbox_current", "value": 8}, blocking=True
    )
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator, 2)
    assert hass.states.get("switch.slow").state == "on"

    async def _respond_after_retry(delay, result=None):
        freezer.tick(timedelta(seconds=delay))
        if SlowSwitch.sent >= 2:
            state = hass.states.get("switch.slow")
            hass.states.async_set("switch.slow", "off", state.attributes if state else {})
        return result

    monkeypatch.setattr(
        "custom_components.chargeplan.charger_controller.asyncio.sleep",
        _respond_after_retry,
    )
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert 1 <= SlowSwitch.sent <= 3
    assert hass.states.get("switch.slow").state == "off"
    assert float(hass.states.get("number.wallbox_current").state) == 8
