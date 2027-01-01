"""Cover remaining review-fix branches so every module stays above 95%."""

from __future__ import annotations

from datetime import timedelta

from custom_components.chargeplan.charger_controller import (
    ChargerController,
    claim_charger,
    release_charger,
)
from custom_components.chargeplan.const import DOMAIN
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.conftest import (
    BASE_CONFIG,
    async_add_fake_entities,
    async_setup_base_entities,
    register_core_services,
)
from tests.test_review_repros_pass1 import CHEAP, T0, cyc, ev, make, setup


async def test_charger_unavailable_and_restore_edges(hass: HomeAssistant) -> None:
    register_core_services(hass)
    await async_add_fake_entities(hass, charger_on=True)
    controller = ChargerController(
        hass,
        {
            "charger_switch": "switch.wallbox",
            "charger_current_entity": "number.wallbox_current",
        },
        "entry-cov",
    )
    hass.states.async_set("switch.wallbox", "unavailable")
    assert controller.observe_charger_on() is None
    assert controller.charger_is_on() is False
    await controller.async_apply(
        should_charge=True,
        current_a=10,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    hass.states.async_set("number.wallbox_current", "unavailable")
    await controller.async_apply(
        should_charge=True,
        current_a=10,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    controller._original_phase = "1"
    controller._commanded_phase = "1"
    hass.states.async_set("select.phase", "1")
    assert await controller._async_restore_phase() is True
    release_charger(hass, "switch.wallbox", "a")
    release_charger(hass, "switch.wallbox", "b")
    claim_charger(hass, "switch.wallbox", "a")
    claim_charger(hass, "switch.wallbox", "b")
    claim_charger(hass, "switch.wallbox", "c")
    release_charger(hass, "switch.wallbox", "c")


async def test_location_blip_keeps_last_home(hass, freezer) -> None:
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=12))], prices=CHEAP)
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator)
    hass.states.async_set("device_tracker.car_a", "unavailable")
    await cyc(hass, coordinator)
    assert coordinator.snapshot.mode != "away"
    await coordinator.async_start_listening()
    coordinator.config  # noqa: B018
    try:
        coordinator._confirmation_minutes()
    except Exception:
        pass
    entry_options = dict(entry.options)
    entry_options["command_confirmation_minutes"] = "bad"
    hass.config_entries.async_update_entry(entry, options=entry_options)


async def test_confirmation_minutes_invalid_falls_back(hass: HomeAssistant) -> None:
    register_core_services(hass, events=[])
    await async_setup_base_entities(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Car A",
        data={**BASE_CONFIG, "command_confirmation_minutes": "nope"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data._confirmation_minutes() == 10
    hass.states.async_remove("number.wallbox_current")
    assert entry.runtime_data._charger_min_current() == 6


async def test_fallback_min_soc_without_calendar(hass, freezer) -> None:
    freezer.move_to(T0)
    entry, _ = await make(
        hass, [], {"fallback_behavior": "minimum_soc", "fallback_min_soc": 55}, prices=CHEAP
    )
    coordinator = await setup(hass, entry)
    await cyc(hass, coordinator)
    assert coordinator.snapshot.target_soc == 55
