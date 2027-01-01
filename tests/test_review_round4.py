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
