"""Regression tests that lock in every HACS review point from frenck."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from custom_components.chargeplan.charger_controller import ChargerController, get_claim
from custom_components.chargeplan.const import DOMAIN
from custom_components.chargeplan.preconditioning import PreconditioningController
from custom_components.chargeplan.presence import is_car_home
from custom_components.chargeplan.repairs import async_create_fix_flow
from custom_components.chargeplan.upgrade_notice import issue_id_for_entry
from homeassistant.components.climate.const import HVACMode
from homeassistant.components.number import NumberEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.entity_component import DATA_INSTANCES
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from tests.conftest import (
    BASE_CONFIG,
    FakeClimate,
    FakeNumber,
    FakeSwitch,
    _async_component,
    async_add_fake_entities,
    async_setup_base_entities,
    register_core_services,
)

NOW = datetime(2026, 6, 2, 7, 45, tzinfo=UTC)
DEADLINE = datetime(2026, 6, 2, 8, 0, tzinfo=UTC)


class SaveCounter:
    """Count Store.async_save calls."""

    def __init__(self) -> None:
        self.count = 0

    def attach(self, store: Any) -> None:
        original = store.async_save

        async def _wrapped(data: Any) -> None:
            self.count += 1
            await original(data)

        store.async_save = _wrapped


class SlowClimate(FakeClimate):
    """Climate that accepts commands without reporting the new state yet."""

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        return

    async def async_turn_on(self) -> None:
        return

    async def async_turn_off(self) -> None:
        return


class SlowSwitch(FakeSwitch):
    """Switch that accepts commands without reporting the new state yet."""

    async def async_turn_on(self, **kwargs: Any) -> None:
        return

    async def async_turn_off(self, **kwargs: Any) -> None:
        return


class StickyNumber(FakeNumber):
    """Number entity that ignores writes so the reported state stays stale."""

    async def async_set_native_value(self, value: float) -> None:
        return


def _listen_service(hass: HomeAssistant, domain: str, service: str) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def _capture(event) -> None:
        if event.data.get("domain") == domain and event.data.get("service") == service:
            calls.append(dict(event.data.get("service_data") or {}))

    hass.bus.async_listen("call_service", _capture)
    return calls


async def test_review1_climate_uses_configured_mode_not_always_heat(
    hass: HomeAssistant,
) -> None:
    climate_component = await _async_component(hass, "climate")
    entity = FakeClimate("climate.car")
    entity._attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT, HVACMode.COOL]
    await climate_component.async_add_entities([entity])
    await hass.async_block_till_done()
    calls = _listen_service(hass, "climate", "set_hvac_mode")
    controller = PreconditioningController()
    await controller.async_start(hass, "climate.car", DEADLINE, "cool")
    await hass.async_block_till_done()
    assert hass.states.get("climate.car").state == "cool"
    assert calls and calls[0]["hvac_mode"] == "cool"


async def test_review1_climate_command_is_not_resent_each_cycle(
    hass: HomeAssistant,
) -> None:
    await async_add_fake_entities(hass, climates=["climate.car"])
    calls = _listen_service(hass, "climate", "turn_on")
    controller = PreconditioningController()
    await controller.async_start(hass, "climate.car", DEADLINE)
    await controller.async_start(hass, "climate.car", DEADLINE)
    await hass.async_block_till_done()
    assert len(calls) == 1


async def test_review1_climate_service_errors_are_handled(hass: HomeAssistant) -> None:
    hass.states.async_set("climate.missing", "off", {"hvac_modes": ["off", "heat"]})
    controller = PreconditioningController()
    await controller.async_start(hass, "climate.missing", DEADLINE)
    await controller.async_stop(hass, "climate.missing")


async def test_review1_only_turns_off_climate_chargeplan_started(
    hass: HomeAssistant,
) -> None:
    await async_add_fake_entities(hass, climates=["climate.car"])
    hass.states.async_set("climate.car", "heat")
    controller = PreconditioningController()
    await controller.async_start(hass, "climate.car", DEADLINE)
    await controller.async_stop(hass, "climate.car")
    assert hass.states.get("climate.car").state == "heat"
    assert controller.started_by_us is False


async def test_review1_custom_zone_matches_tracker_zone_name(hass: HomeAssistant) -> None:
    hass.states.async_set("zone.werkplaats", "0", {"friendly_name": "Werkplaats"})
    hass.states.async_set("device_tracker.car_a", "Werkplaats")
    assert is_car_home(hass, "device_tracker.car_a", "zone.werkplaats") is True
    hass.states.async_set("device_tracker.car_a", "home")
    assert is_car_home(hass, "device_tracker.car_a", "zone.werkplaats") is False


async def test_review1_charger_current_and_phase_not_rewritten_each_cycle(
    hass: HomeAssistant,
) -> None:
    register_core_services(hass)
    await async_add_fake_entities(hass, charger_on=True)
    current_writes = _listen_service(hass, "number", "set_value")
    phase_writes = _listen_service(hass, "select", "select_option")
    hass.states.async_set(
        "number.wallbox_current", "12", {"min": 6, "max": 16, "step": 1}
    )
    hass.states.async_set("select.wallbox_phase", "3")
    controller = ChargerController(
        hass,
        {
            "charger_switch": "switch.wallbox",
            "charger_current_entity": "number.wallbox_current",
            "phase_mode_entity": "select.wallbox_phase",
            "phase_1_value": "1",
            "phase_3_value": "3",
        },
        "entry-a",
    )
    for _ in range(3):
        await controller.async_apply(
            should_charge=True,
            current_a=12,
            phases=3,
            stop_manual=False,
            allow_commands=True,
        )
    await hass.async_block_till_done()
    assert current_writes == []
    assert phase_writes == []


async def test_review1_optional_fields_use_suggested_value_and_can_be_cleared(
    hass: HomeAssistant,
) -> None:
    from homeassistant.data_entry_flow import FlowResultType

    register_core_services(hass)
    await async_setup_base_entities(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Car A",
        data={**BASE_CONFIG, "connection_sensor": "binary_sensor.car_a_plugged"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "user"}
    )
    schema = result["data_schema"].schema
    connection_key = next(key for key in schema if str(key) == "connection_sensor")
    assert connection_key.description == {
        "suggested_value": "binary_sensor.car_a_plugged"
    }
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "car_name": "Car A",
            "soc_sensor": "sensor.car_a_soc",
            "battery_capacity_kwh": 60,
            "location_entity": "device_tracker.car_a",
            "home_zone": "zone.home",
            "connected_states": "connected,charging",
        },
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options.get("connection_sensor") in ("", None)


async def test_review2_repairs_flow_starts_with_issue_id_and_shows_confirm_form(
    hass: HomeAssistant,
) -> None:
    register_core_services(hass, events=[])
    await async_setup_base_entities(hass)
    entry = MockConfigEntry(domain=DOMAIN, title="Car A", data=BASE_CONFIG, minor_version=1)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    issue_id = issue_id_for_entry(entry.entry_id)
    flow = await async_create_fix_flow(hass, issue_id, {"entry_id": entry.entry_id})
    flow.hass = hass
    flow.data = {"entry_id": entry.entry_id}
    result = await flow.async_step_init({"issue_id": issue_id})
    assert result["type"] == "form"
    assert result["step_id"] == "confirm"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None
    assert "issue_id" not in entry.options


async def test_review2_ownership_survives_moved_calendar_event(
    hass: HomeAssistant,
) -> None:
    await async_add_fake_entities(hass, climates=["climate.car"])
    controller = PreconditioningController()
    await controller.async_start(hass, "climate.car", DEADLINE)
    await hass.async_block_till_done()
    await controller.async_start(hass, "climate.car", DEADLINE + timedelta(minutes=25))
    assert controller.started_by_us is True
    await controller.async_stop(hass, "climate.car")
    await hass.async_block_till_done()
    assert hass.states.get("climate.car").state == "off"


async def test_review2_ownership_survives_restart(hass: HomeAssistant) -> None:
    await async_add_fake_entities(hass, climates=["climate.car"])
    first = PreconditioningController(hass, "entry-a")
    await first.async_load()
    await first.async_start(hass, "climate.car", DEADLINE)
    await hass.async_block_till_done()
    restored = PreconditioningController(hass, "entry-a")
    await restored.async_load()
    assert restored.started_by_us is True
    await restored.async_stop(hass, "climate.car")
    await hass.async_block_till_done()
    assert hass.states.get("climate.car").state == "off"


async def test_review2_changing_entity_stops_the_one_chargeplan_started(
    hass: HomeAssistant,
) -> None:
    await async_add_fake_entities(
        hass, extra_switches=["switch.old_cabin", "switch.new_cabin"]
    )
    controller = PreconditioningController()
    await controller.async_start(hass, "switch.old_cabin", DEADLINE)
    await hass.async_block_till_done()
    await controller.async_start(hass, "switch.new_cabin", DEADLINE)
    await hass.async_block_till_done()
    assert hass.states.get("switch.old_cabin").state == "off"
    assert hass.states.get("switch.new_cabin").state == "on"


async def test_review3_climate_turned_off_by_user_during_window_stays_off(
    hass: HomeAssistant,
) -> None:
    await async_add_fake_entities(hass, climates=["climate.car"])
    calls = _listen_service(hass, "climate", "turn_on")
    controller = PreconditioningController()
    await controller.async_start(hass, "climate.car", DEADLINE)
    await hass.async_block_till_done()
    await hass.services.async_call(
        "climate", "turn_off", {"entity_id": "climate.car"}, blocking=True
    )
    await controller.async_start(hass, "climate.car", DEADLINE)
    await hass.async_block_till_done()
    assert hass.states.get("climate.car").state == "off"
    assert len(calls) == 1


async def test_review3_no_repeated_start_while_car_is_slow_to_report(
    hass: HomeAssistant,
) -> None:
    climate_component = await _async_component(hass, "climate")
    switch_component = await _async_component(hass, "switch")
    await climate_component.async_add_entities([SlowClimate("climate.slow_car")])
    await switch_component.async_add_entities([SlowSwitch("switch.slow_cabin")])
    await hass.async_block_till_done()
    climate_calls = _listen_service(hass, "climate", "turn_on")
    switch_calls = _listen_service(hass, "switch", "turn_on")
    climate = PreconditioningController()
    switch = PreconditioningController()
    for _ in range(4):
        await climate.async_start(hass, "climate.slow_car", DEADLINE)
        await switch.async_start(hass, "switch.slow_cabin", DEADLINE)
    await hass.async_block_till_done()
    assert hass.states.get("climate.slow_car").state == "off"
    assert hass.states.get("switch.slow_cabin").state == "off"
    assert len(climate_calls) == 1
    assert len([call for call in switch_calls if call.get("entity_id") == "switch.slow_cabin"]) == 1


async def test_review3_no_storage_save_on_repeated_stop_or_start_without_change(
    hass: HomeAssistant,
) -> None:
    await async_add_fake_entities(hass, climates=["climate.car"])
    controller = PreconditioningController(hass, "entry-save")
    await controller.async_load()
    saves = SaveCounter()
    assert controller._store is not None
    saves.attach(controller._store)

    await controller.async_stop(hass, "climate.car")
    await controller.async_stop(hass, "climate.car")
    assert saves.count == 0

    await controller.async_start(hass, "climate.car", DEADLINE)
    await hass.async_block_till_done()
    await controller.async_start(hass, "climate.car", DEADLINE)
    after_confirm = saves.count
    assert after_confirm >= 1
    await controller.async_start(hass, "climate.car", DEADLINE)
    await controller.async_start(hass, "climate.car", DEADLINE)
    assert saves.count == after_confirm

    await controller.async_stop(hass, "climate.car")
    after_stop = saves.count
    await controller.async_stop(hass, "climate.car")
    await controller.async_stop(hass, "climate.car")
    assert saves.count == after_stop


async def test_review3_moved_window_end_updates_started_for_once(
    hass: HomeAssistant,
) -> None:
    await async_add_fake_entities(hass, climates=["climate.car"])
    calls = _listen_service(hass, "climate", "turn_on")
    controller = PreconditioningController(hass, "entry-move")
    await controller.async_load()
    saves = SaveCounter()
    assert controller._store is not None
    saves.attach(controller._store)

    await controller.async_start(hass, "climate.car", DEADLINE)
    await hass.async_block_till_done()
    moved = DEADLINE + timedelta(minutes=30)
    await controller.async_start(hass, "climate.car", moved)
    after_move = saves.count
    await controller.async_start(hass, "climate.car", moved)
    await controller.async_start(hass, "climate.car", moved)
    assert controller.started_for == moved
    assert controller.started_by_us is True
    assert saves.count == after_move
    assert after_move == 2
    assert len(calls) == 1


async def test_review3_charger_storage_saves_only_when_ownership_changes(
    hass: HomeAssistant,
) -> None:
    register_core_services(hass)
    await async_add_fake_entities(hass, charger_on=False)
    controller = ChargerController(
        hass, {"charger_switch": "switch.wallbox"}, "entry-charger"
    )
    await controller.async_load()
    saves = SaveCounter()
    saves.attach(controller._store)
    await controller.async_apply(
        should_charge=False,
        current_a=None,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    after_idle = saves.count
    await controller.async_apply(
        should_charge=False,
        current_a=None,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    assert saves.count == after_idle
    await controller.async_release(stop_if_started=False)
    await controller.async_apply(
        should_charge=True,
        current_a=None,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    assert saves.count > after_idle
    await controller.async_apply(
        should_charge=True,
        current_a=None,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    after_confirm = saves.count
    await controller.async_apply(
        should_charge=True,
        current_a=None,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    assert saves.count == after_confirm


async def test_review3_slow_charger_current_is_not_rewritten_each_cycle(
    hass: HomeAssistant,
) -> None:
    register_core_services(hass)
    number_component = await _async_component(hass, "number")
    await async_add_fake_entities(hass, charger_on=True)
    await number_component.async_add_entities([StickyNumber("number.sticky_current", 16)])
    writes = _listen_service(hass, "number", "set_value")
    controller = ChargerController(
        hass,
        {
            "charger_switch": "switch.wallbox",
            "charger_current_entity": "number.sticky_current",
        },
        "entry-a",
    )
    for _ in range(3):
        await controller.async_apply(
            should_charge=True,
            current_a=10,
            phases=None,
            stop_manual=False,
            allow_commands=True,
        )
    await hass.async_block_till_done()
    sticky_writes = [
        call for call in writes if call.get("entity_id") == "number.sticky_current"
    ]
    assert len(sticky_writes) == 1


async def _setup_idle_entry(
    hass: HomeAssistant,
    *,
    options: dict[str, Any] | None = None,
    location: str = "home",
    plugged: str = "on",
    charger: str = "off",
):
    register_core_services(hass, events=[])
    await async_setup_base_entities(
        hass, location=location, plugged=plugged, charger=charger
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Car A",
        data=BASE_CONFIG,
        options=options or {"stop_manual_charging": True},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry, entry.runtime_data


def _wallbox_calls(calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [call for call in calls if call.get("entity_id") == "switch.wallbox"]


async def test_stop_manual_plugin_autostart_while_idle_sends_one_turn_off(
    hass: HomeAssistant,
) -> None:
    """Plug-in auto-start while idle is stopped once when stop_manual_charging is on."""
    entry, coordinator = await _setup_idle_entry(hass, plugged="off", charger="off")
    off_calls = _listen_service(hass, "switch", "turn_off")

    hass.states.async_set("binary_sensor.car_a_plugged", "on")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.data.mode == "idle"
    assert hass.states.get("switch.wallbox").state == "off"

    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.wallbox"}, blocking=True
    )
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert coordinator.data.mode == "idle"
    assert hass.states.get("switch.wallbox").state == "off"
    assert len(_wallbox_calls(off_calls)) == 1


async def test_stop_manual_plugin_autostart_retries_only_when_unconfirmed(
    hass: HomeAssistant, freezer
) -> None:
    """Unconfirmed auto-start stop uses the bounded confirm-and-retry, not a command storm."""
    entry, coordinator = await _setup_idle_entry(
        hass,
        options={"stop_manual_charging": True, "command_confirmation_minutes": 10},
        charger="on",
    )
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("switch.wallbox").state == "off"

    wallbox = hass.data[DATA_INSTANCES]["switch"].get_entity("switch.wallbox")
    assert wallbox is not None

    async def _ignore_turn_off(**kwargs: Any) -> None:
        return

    wallbox.async_turn_off = _ignore_turn_off
    off_calls = _listen_service(hass, "switch", "turn_off")

    hass.states.async_set("switch.wallbox", "on")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert len(_wallbox_calls(off_calls)) == 1

    for _ in range(3):
        await coordinator.async_refresh()
    assert len(_wallbox_calls(off_calls)) == 1

    freezer.tick(timedelta(minutes=10))
    async_fire_time_changed(hass)
    await coordinator.async_refresh()
    assert len(_wallbox_calls(off_calls)) == 2
    freezer.tick(timedelta(minutes=10))
    async_fire_time_changed(hass)
    await coordinator.async_refresh()
    assert len(_wallbox_calls(off_calls)) == 3
    freezer.tick(timedelta(minutes=10))
    async_fire_time_changed(hass)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert len(_wallbox_calls(off_calls)) == 3
    assert "command_unconfirmed" in coordinator.data.warnings


async def test_stop_manual_charger_turns_itself_on_while_idle_is_stopped_once(
    hass: HomeAssistant,
) -> None:
    """A charger that turns itself on after ChargePlan wanted it off is stopped once."""
    entry, coordinator = await _setup_idle_entry(hass, charger="on")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("switch.wallbox").state == "off"
    assert coordinator.data.mode == "idle"

    off_calls = _listen_service(hass, "switch", "turn_off")
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.wallbox"}, blocking=True
    )
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert hass.states.get("switch.wallbox").state == "off"
    assert len(_wallbox_calls(off_calls)) == 1


async def test_stop_manual_off_leaves_charger_that_turns_itself_on(
    hass: HomeAssistant,
) -> None:
    """With stop_manual_charging off, a charger ChargePlan did not start is left on."""
    entry, coordinator = await _setup_idle_entry(
        hass, options={"stop_manual_charging": False}, charger="off"
    )
    await coordinator.async_refresh()
    off_calls = _listen_service(hass, "switch", "turn_off")

    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.wallbox"}, blocking=True
    )
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert coordinator.data.mode == "idle"
    assert hass.states.get("switch.wallbox").state == "on"
    assert _wallbox_calls(off_calls) == []


async def test_stop_manual_idle_cycles_do_not_write_storage(
    hass: HomeAssistant,
) -> None:
    """Idle coordinator cycles must not rewrite charger ownership storage."""
    entry, coordinator = await _setup_idle_entry(hass, charger="off")
    saves = SaveCounter()
    saves.attach(coordinator._charger._store)
    await coordinator.async_refresh()
    await coordinator.async_refresh()
    await coordinator.async_refresh()
    assert saves.count == 0


async def test_stop_manual_planned_start_still_works_after_autostart_stop(
    hass: HomeAssistant,
) -> None:
    """After stopping an auto-start, ChargePlan can still start a planned charge."""
    entry, coordinator = await _setup_idle_entry(hass, plugged="off", charger="off")
    hass.states.async_set("binary_sensor.car_a_plugged", "on")
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.wallbox"}, blocking=True
    )
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("switch.wallbox").state == "off"

    coordinator.settings.boost_enabled = True
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.data.mode == "boost"
    assert hass.states.get("switch.wallbox").state == "on"
    assert coordinator._charger.started_by_us is True


async def test_plugin_after_confirmed_off_starts_new_charger_intent(
    hass: HomeAssistant,
) -> None:
    """A later plug-in resets the previous off intent so auto-start is stopped again."""
    entry, coordinator = await _setup_idle_entry(hass, charger="on")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("switch.wallbox").state == "off"

    hass.states.async_set("binary_sensor.car_a_plugged", "off")
    hass.states.async_set("device_tracker.car_a", "not_home")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    claim = get_claim(hass, "switch.wallbox")
    assert claim.owner is None
    assert claim.claims == set()
    assert coordinator.data.mode == "away"

    hass.states.async_set("device_tracker.car_a", "home")
    await coordinator.async_refresh()
    hass.states.async_set("binary_sensor.car_a_plugged", "on")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.data.mode == "idle"
    claim = get_claim(hass, "switch.wallbox")
    assert claim.owner == entry.entry_id
    assert claim.conflict is False

    off_calls = _listen_service(hass, "switch", "turn_off")
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.wallbox"}, blocking=True
    )
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("switch.wallbox").state == "off"
    assert len(_wallbox_calls(off_calls)) == 1


async def test_charger_claim_released_after_hours_away(
    hass: HomeAssistant, freezer
) -> None:
    """Ownership must not stay stale after the car was away and unplugged for hours."""
    entry, coordinator = await _setup_idle_entry(hass, charger="off")
    claim = get_claim(hass, "switch.wallbox")
    assert claim.owner == entry.entry_id

    hass.states.async_set("binary_sensor.car_a_plugged", "off")
    hass.states.async_set("device_tracker.car_a", "not_home")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    freezer.tick(timedelta(hours=8))
    async_fire_time_changed(hass)
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    claim = get_claim(hass, "switch.wallbox")
    assert claim.owner is None
    assert entry.entry_id not in claim.claims
    assert claim.conflict is False
    assert coordinator.data.mode == "away"
    assert coordinator._charger.started_by_us is False
    assert coordinator._charger._off_confirm.attempts == 0
    assert coordinator._charger._off_confirm.seen is False
    assert coordinator._charger._off_confirm.override is False


class ChargeLimitNumber(NumberEntity):
    """Writable car charge limit used by auto-raise tests."""

    _attr_should_poll = False
    _attr_native_min_value = 50
    _attr_native_max_value = 100
    _attr_native_step = 10

    def __init__(self, value: float = 80) -> None:
        self.entity_id = "number.car_limit"
        self._attr_unique_id = self.entity_id
        self._attr_name = "car_limit"
        self._attr_native_value = value

    async def async_set_native_value(self, value: float) -> None:
        self._attr_native_value = value
        self.async_write_ha_state()


async def _setup_limit_entry(hass: HomeAssistant, *, event_summary: str, event_key: str):
    from custom_components.chargeplan.calendar_parser import CalendarTarget

    register_core_services(hass, events=[])
    await async_setup_base_entities(hass, soc=40)
    number_component = await _async_component(hass, "number")
    await number_component.async_add_entities([ChargeLimitNumber(80)])
    await hass.async_block_till_done()
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Car A",
        data={**BASE_CONFIG, "car_charge_limit_entity": "number.car_limit"},
        options={"stop_manual_charging": True},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    coordinator.settings.auto_raise_enabled = True
    from homeassistant.util import dt as dt_util

    deadline = dt_util.now() + timedelta(hours=8)
    coordinator._calendar_target = CalendarTarget(
        100,
        deadline,
        event_summary,
        None,
        "idle",
        True,
        True,
        event_key=event_key,
    )
    coordinator._calendar_fetched_at = deadline
    coordinator._force_calendar = False
    return entry, coordinator


async def test_review4_charge_limit_raises_again_for_a_later_event(
    hass: HomeAssistant,
) -> None:
    """A confirmed raise must not block the next 100% event after a manual reset."""
    from custom_components.chargeplan.calendar_parser import CalendarTarget
    from homeassistant.util import dt as dt_util

    entry, coordinator = await _setup_limit_entry(
        hass, event_summary="Car A 100% trip", event_key="trip-1"
    )
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert float(hass.states.get("number.car_limit").state) == 100

    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": "number.car_limit", "value": 80},
        blocking=True,
    )
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert float(hass.states.get("number.car_limit").state) == 80

    coordinator._calendar_target = CalendarTarget(
        100,
        dt_util.now() + timedelta(hours=10),
        "Car A 100% later",
        None,
        "idle",
        True,
        True,
        event_key="trip-2",
    )
    coordinator._force_calendar = False
    coordinator._calendar_fetched_at = dt_util.now()
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert float(hass.states.get("number.car_limit").state) == 100
    assert entry.runtime_data is coordinator


async def test_review4_boost_starts_charging_after_manual_stop(
    hass: HomeAssistant,
) -> None:
    """Boost is a new charger intent, even when the planned slot already wanted charge."""
    from custom_components.chargeplan.calendar_parser import CalendarTarget
    from homeassistant.util import dt as dt_util

    entry, coordinator = await _setup_idle_entry(hass, charger="off")
    coordinator._calendar_target = CalendarTarget(
        90,
        dt_util.now() + timedelta(minutes=20),
        "Car A 90%",
        None,
        "idle",
        True,
        True,
        event_key="slot-1",
    )
    coordinator._calendar_fetched_at = dt_util.now()
    coordinator._force_calendar = False
    hass.states.async_set("sensor.car_a_soc", "20")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.data.charging is True
    assert hass.states.get("switch.wallbox").state == "on"

    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.wallbox"}, blocking=True
    )
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("switch.wallbox").state == "off"

    coordinator.settings.boost_enabled = True
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.data.mode == "boost"
    assert hass.states.get("switch.wallbox").state == "on"
    assert entry.runtime_data is coordinator


async def test_review4_boost_starts_charging_after_unconfirmed_starts(
    hass: HomeAssistant, freezer
) -> None:
    """Boost starts a new intent after three unconfirmed charger start commands."""
    from custom_components.chargeplan.calendar_parser import CalendarTarget
    from homeassistant.util import dt as dt_util

    entry, coordinator = await _setup_idle_entry(
        hass,
        options={"stop_manual_charging": True, "command_confirmation_minutes": 10},
        charger="off",
    )
    wallbox = hass.data[DATA_INSTANCES]["switch"].get_entity("switch.wallbox")
    assert wallbox is not None

    async def _ignore_turn_on(**kwargs: Any) -> None:
        return

    wallbox.async_turn_on = _ignore_turn_on
    on_calls = _listen_service(hass, "switch", "turn_on")
    coordinator._calendar_target = CalendarTarget(
        90,
        dt_util.now() + timedelta(hours=3),
        "Car A 90%",
        None,
        "idle",
        True,
        True,
        event_key="slot-unconfirmed",
    )
    coordinator._calendar_fetched_at = dt_util.now()
    coordinator._force_calendar = False
    hass.states.async_set("sensor.car_a_soc", "20")

    await coordinator.async_refresh()
    for _ in range(3):
        freezer.tick(timedelta(minutes=10))
        async_fire_time_changed(hass)
        coordinator._calendar_target = CalendarTarget(
            90,
            dt_util.now() + timedelta(hours=3),
            "Car A 90%",
            None,
            "idle",
            True,
            True,
            event_key="slot-unconfirmed",
        )
        coordinator._calendar_fetched_at = dt_util.now()
        coordinator._force_calendar = False
        await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator._charger._on_confirm.attempts == 3
    assert coordinator._charger._on_confirm.gave_up is True
    assert len(_wallbox_calls(on_calls)) == 3
    assert hass.states.get("switch.wallbox").state == "off"

    coordinator.settings.boost_enabled = True
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.data.mode == "boost"
    assert len(_wallbox_calls(on_calls)) == 4
    assert entry.runtime_data is coordinator


async def test_review4_precon_already_on_then_user_off_stays_off(
    hass: HomeAssistant,
) -> None:
    """A climate that was already on is handled; turning it off must not restart it."""
    await async_add_fake_entities(hass, climates=["climate.car"])
    hass.states.async_set("climate.car", "heat")
    calls = _listen_service(hass, "climate", "turn_on")
    controller = PreconditioningController()
    await controller.async_start(hass, "climate.car", DEADLINE)
    await hass.services.async_call(
        "climate", "turn_off", {"entity_id": "climate.car"}, blocking=True
    )
    await controller.async_start(hass, "climate.car", DEADLINE)
    await hass.async_block_till_done()
    assert hass.states.get("climate.car").state == "off"
    assert calls == []
    assert controller.started_by_us is False


async def test_review_diagnostics_redact_car_name(hass: HomeAssistant) -> None:
    """Diagnostics must not include the configured car name."""
    from custom_components.chargeplan.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    register_core_services(hass, events=[])
    await async_setup_base_entities(hass)
    entry = MockConfigEntry(domain=DOMAIN, title="Car A", data=BASE_CONFIG)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["entry"]["data"]["car_name"] == "**REDACTED**"
    assert "Car A" not in str(diagnostics)


async def test_review_power_underread_is_untrusted(hass, freezer) -> None:
    """A 500 W under-read is not trusted for a stale SoC estimate."""
    from tests.test_review_round6 import test_stale_soc_500w_underread_is_untrusted

    await test_stale_soc_500w_underread_is_untrusted(hass, freezer)


async def test_review_precon_is_bound_to_calendar_event(hass, freezer) -> None:
    """A later calendar event starts its own preconditioning window."""
    from tests.test_review_round6 import test_second_event_starts_precon_after_car_timer

    await test_second_event_starts_precon_after_car_timer(hass, freezer)
