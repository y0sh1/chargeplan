"""Round-5 regressions for stale SoC, fresh presence, and removal claims."""

from datetime import timedelta

import pytest
from custom_components.chargeplan.charger_controller import get_claim

from tests.test_review_new_findings_a import SlowSwitch, slow_entry
from tests.test_review_repros_pass1 import CHEAP, T0, cyc, ev, make, on, setup


@pytest.mark.parametrize("power", ["unavailable", "0", "3600"])
async def test_stale_soc_reaches_real_target(hass, freezer, power):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=10))], prices=[0.1] * 30, soc=75)
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator)
    assert on(hass) == "on"
    hass.states.async_set("sensor.car_a_soc", "unavailable")
    if power == "unavailable":
        hass.states.async_set("sensor.wallbox_power", "unavailable")
        charge_w = 3600
    else:
        hass.states.async_set("sensor.wallbox_power", power, {"unit_of_measurement": "W"})
        charge_w = 3600 if power == "0" else int(power)
    real_soc = 75.0
    for _ in range(12):
        if on(hass) == "on":
            real_soc += (charge_w / 1000) * (10 / 60) * 0.9 / 60 * 100
        freezer.tick(timedelta(minutes=10))
        await cyc(hass, coordinator)
        if real_soc >= 80:
            break
    assert real_soc >= 80, f"stopped at real SoC {real_soc:.1f}%"


@pytest.mark.parametrize(
    "expired,gone_entity,gone_state",
    [
        ("device_tracker.car_a", "binary_sensor.car_a_plugged", "off"),
        ("binary_sensor.car_a_plugged", "device_tracker.car_a", "not_home"),
    ],
)
async def test_fresh_gone_releases_when_other_presence_expired(
    hass, freezer, expired, gone_entity, gone_state
):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=12))], prices=CHEAP, soc=40)
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator)
    assert on(hass) == "on" and coordinator._charger.started_by_us
    hass.states.async_set(expired, "unavailable")
    freezer.tick(timedelta(minutes=16))
    await cyc(hass, coordinator)
    hass.states.async_set(gone_entity, gone_state)
    await cyc(hass, coordinator, 2)
    assert on(hass) == "off"
    assert not get_claim(hass, "switch.wallbox").claims


async def test_removal_keeps_claim_until_stop_bound(hass, freezer, monkeypatch):
    freezer.move_to(T0)
    entry = await slow_entry(hass)
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator, 2)
    assert hass.states.get("switch.slow").state == "on"
    seen_claim_during_retry = {"held": False}

    async def _hold_claim(delay, result=None):
        freezer.tick(timedelta(seconds=delay))
        if get_claim(hass, "switch.slow").claims:
            seen_claim_during_retry["held"] = True
        return result

    monkeypatch.setattr(
        "custom_components.chargeplan.charger_controller.asyncio.sleep",
        _hold_claim,
    )
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert seen_claim_during_retry["held"]
    assert SlowSwitch.sent <= 3
    assert not get_claim(hass, "switch.slow").claims
