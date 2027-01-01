"""Table-driven transitions for command intent trackers."""

from __future__ import annotations

from datetime import timedelta

import pytest
from custom_components.chargeplan.charger_controller import ChargerController
from custom_components.chargeplan.command_confirm import (
    MAX_COMMAND_SENDS,
    ConfirmTracker,
    IntentIdentity,
)
from custom_components.chargeplan.preconditioning import PreconditioningController
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from tests.conftest import async_add_fake_entities, register_core_services
from tests.test_hacs_review_regressions import SlowSwitch, _listen_service

DEADLINE = dt_util.parse_datetime("2026-06-02T08:00:00+00:00")
GRACE = timedelta(minutes=10)


def _now():
    return dt_util.now()


@pytest.mark.parametrize(
    ("case", "expect_send", "expect_override", "expect_gave_up"),
    [
        ("confirm_in_time", False, False, False),
        ("never_confirm", False, False, True),
        ("manual_change_after_confirm", False, True, False),
        ("preexisting_state", False, False, False),
        ("new_intent_after_override", True, False, False),
        ("restart", False, False, False),
    ],
)
def test_confirm_tracker_transitions(
    case: str,
    expect_send: bool,
    expect_override: bool,
    expect_gave_up: bool,
    freezer,
) -> None:
    tracker = ConfirmTracker()
    identity = IntentIdentity("switch.wallbox", "on", "charge")
    tracker.bind(identity)
    if case == "confirm_in_time":
        tracker.record_send(_now())
        tracker.observe(True)
    elif case == "never_confirm":
        for _ in range(MAX_COMMAND_SENDS):
            assert tracker.should_send(_now(), GRACE) is True
            tracker.record_send(_now())
            freezer.tick(GRACE)
        assert tracker.exhausted_without_confirm(_now(), GRACE) is True
        assert tracker.attempts == MAX_COMMAND_SENDS
    elif case == "manual_change_after_confirm":
        tracker.record_send(_now())
        tracker.observe(True)
        tracker.observe(False)
    elif case == "preexisting_state":
        tracker.mark_handled()
    elif case == "new_intent_after_override":
        tracker.record_send(_now())
        tracker.observe(True)
        tracker.observe(False)
        tracker.bind(IntentIdentity("switch.wallbox", "on", "boost"))
    elif case == "restart":
        tracker.record_send(_now())
        tracker.observe(True)
        restored = ConfirmTracker()
        restored.load_dict(tracker.as_dict())
        tracker = restored
        tracker.bind(identity)
        tracker.observe(True)
    assert tracker.should_send(_now(), GRACE) is expect_send
    assert tracker.override is expect_override
    assert tracker.gave_up is expect_gave_up


async def test_charger_on_tracker_confirm_override_and_new_boost_intent(
    hass: HomeAssistant,
) -> None:
    register_core_services(hass)
    await async_add_fake_entities(hass, charger_on=False)
    controller = ChargerController(
        hass, {"charger_switch": "switch.wallbox"}, "entry-intent"
    )
    await controller.async_apply(
        should_charge=True,
        current_a=None,
        phases=None,
        stop_manual=False,
        allow_commands=True,
        intent_reason="charge",
    )
    await hass.async_block_till_done()
    assert hass.states.get("switch.wallbox").state == "on"
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.wallbox"}, blocking=True
    )
    await controller.async_apply(
        should_charge=True,
        current_a=None,
        phases=None,
        stop_manual=False,
        allow_commands=True,
        intent_reason="charge",
    )
    assert hass.states.get("switch.wallbox").state == "off"
    await controller.async_reset_intent()
    await controller.async_apply(
        should_charge=True,
        current_a=None,
        phases=None,
        stop_manual=False,
        allow_commands=True,
        intent_reason="boost",
    )
    await hass.async_block_till_done()
    assert hass.states.get("switch.wallbox").state == "on"


async def test_charger_off_stop_manual_new_unwanted_start_is_stopped_again(
    hass: HomeAssistant,
) -> None:
    register_core_services(hass)
    await async_add_fake_entities(hass, charger_on=True)
    controller = ChargerController(
        hass, {"charger_switch": "switch.wallbox"}, "entry-off"
    )
    await controller.async_apply(
        should_charge=False,
        current_a=None,
        phases=None,
        stop_manual=True,
        allow_commands=True,
    )
    await hass.async_block_till_done()
    assert hass.states.get("switch.wallbox").state == "off"
    await controller.async_apply(
        should_charge=False,
        current_a=None,
        phases=None,
        stop_manual=True,
        allow_commands=True,
    )
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.wallbox"}, blocking=True
    )
    await controller.async_apply(
        should_charge=False,
        current_a=None,
        phases=None,
        stop_manual=True,
        allow_commands=True,
    )
    await hass.async_block_till_done()
    assert hass.states.get("switch.wallbox").state == "off"


async def test_charger_current_new_value_starts_new_intent(hass: HomeAssistant) -> None:
    register_core_services(hass)
    await async_add_fake_entities(hass, charger_on=True)
    hass.states.async_set(
        "number.wallbox_current", "16", {"min": 6, "max": 16, "step": 1}
    )
    writes = _listen_service(hass, "number", "set_value")
    controller = ChargerController(
        hass,
        {
            "charger_switch": "switch.wallbox",
            "charger_current_entity": "number.wallbox_current",
        },
        "entry-current",
    )
    await controller.async_apply(
        should_charge=True,
        current_a=10,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    await controller.async_apply(
        should_charge=True,
        current_a=10,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    first = [call for call in writes if call.get("entity_id") == "number.wallbox_current"]
    assert len(first) == 1
    await controller.async_apply(
        should_charge=True,
        current_a=8,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    second = [
        call for call in writes if call.get("entity_id") == "number.wallbox_current"
    ]
    assert len(second) == 2


async def test_preconditioning_preexisting_on_then_user_off_stays_off(
    hass: HomeAssistant,
) -> None:
    await async_add_fake_entities(hass, climates=["climate.car"])
    hass.states.async_set("climate.car", "heat")
    calls = _listen_service(hass, "climate", "turn_on")
    controller = PreconditioningController()
    await controller.async_start(hass, "climate.car", DEADLINE, event_key="event-a")
    await hass.services.async_call(
        "climate", "turn_off", {"entity_id": "climate.car"}, blocking=True
    )
    await controller.async_start(hass, "climate.car", DEADLINE, event_key="event-a")
    await hass.async_block_till_done()
    assert hass.states.get("climate.car").state == "off"
    assert calls == []


async def test_preconditioning_new_event_starts_after_override(
    hass: HomeAssistant,
) -> None:
    await async_add_fake_entities(hass, climates=["climate.car"])
    controller = PreconditioningController()
    await controller.async_start(hass, "climate.car", DEADLINE, event_key="event-a")
    await hass.async_block_till_done()
    await hass.services.async_call(
        "climate", "turn_off", {"entity_id": "climate.car"}, blocking=True
    )
    await controller.async_start(hass, "climate.car", DEADLINE, event_key="event-a")
    assert hass.states.get("climate.car").state == "off"
    await controller.async_stop(hass, "climate.car")
    await controller.async_start(
        hass, "climate.car", DEADLINE + timedelta(hours=12), event_key="event-b"
    )
    await hass.async_block_till_done()
    assert hass.states.get("climate.car").state == "heat"


async def test_charger_restart_keeps_override(hass: HomeAssistant) -> None:
    register_core_services(hass)
    await async_add_fake_entities(hass, charger_on=False)
    first = ChargerController(hass, {"charger_switch": "switch.wallbox"}, "entry-rst")
    await first.async_load()
    await first.async_apply(
        should_charge=True,
        current_a=None,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    await hass.async_block_till_done()
    await first.async_apply(
        should_charge=True,
        current_a=None,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.wallbox"}, blocking=True
    )
    await first.async_apply(
        should_charge=True,
        current_a=None,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    restored = ChargerController(hass, {"charger_switch": "switch.wallbox"}, "entry-rst")
    await restored.async_load()
    await restored.async_apply(
        should_charge=True,
        current_a=None,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    assert hass.states.get("switch.wallbox").state == "off"
    assert restored._on_confirm.override is True
    assert restored._on_confirm.identity == "switch.wallbox|on|charge"


async def test_restart_same_event_keeps_override(hass: HomeAssistant) -> None:
    """A persisted override survives a restart when the calendar event is unchanged."""
    from custom_components.chargeplan.const import DOMAIN
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from tests.conftest import BASE_CONFIG, async_setup_base_entities, register_core_services

    now = dt_util.now()
    event = {
        "uid": "trip-same",
        "summary": "Car A 90%",
        "start": (now + timedelta(hours=1)).isoformat(),
        "end": (now + timedelta(minutes=20)).isoformat(),
    }
    register_core_services(hass, events=[event])
    await async_setup_base_entities(hass, soc=20)
    entry = MockConfigEntry(domain=DOMAIN, title="Car A", data=BASE_CONFIG)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    assert hass.states.get("switch.wallbox").state == "on"
    await coordinator.async_refresh()
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.wallbox"}, blocking=True
    )
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator._charger._on_confirm.override is True
    assert "trip-same" in (coordinator._charger._on_confirm.identity or "")

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    restored = entry.runtime_data
    await restored.async_refresh()
    await hass.async_block_till_done()
    assert restored._charger._on_confirm.override is True
    assert hass.states.get("switch.wallbox").state == "off"


async def test_restart_after_event_change_discards_override(hass: HomeAssistant) -> None:
    """A restart after the calendar event changed starts a fresh charger intent."""
    from custom_components.chargeplan.const import DOMAIN
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from tests.conftest import BASE_CONFIG, async_setup_base_entities, register_core_services

    now = dt_util.now()
    events = [
        {
            "uid": "trip-old",
            "summary": "Car A 90%",
            "start": (now + timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(minutes=20)).isoformat(),
        }
    ]
    register_core_services(hass, events=events)
    await async_setup_base_entities(hass, soc=20)
    entry = MockConfigEntry(domain=DOMAIN, title="Car A", data=BASE_CONFIG)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    await coordinator.async_refresh()
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.wallbox"}, blocking=True
    )
    await coordinator.async_refresh()
    assert coordinator._charger._on_confirm.override is True

    events[:] = [
        {
            "uid": "trip-new",
            "summary": "Car A 90%",
            "start": (now + timedelta(hours=2)).isoformat(),
            "end": (now + timedelta(minutes=25)).isoformat(),
        }
    ]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    restored = entry.runtime_data
    restored._force_calendar = True
    await restored.async_refresh()
    await hass.async_block_till_done()
    assert restored._charger._on_confirm.override is False
    assert hass.states.get("switch.wallbox").state == "on"


async def test_slow_charger_never_confirms_three_sends(
    hass: HomeAssistant, freezer
) -> None:
    from tests.conftest import _async_component

    register_core_services(hass)
    switch_component = await _async_component(hass, "switch")
    await switch_component.async_add_entities([SlowSwitch("switch.slow_wallbox")])
    await hass.async_block_till_done()
    calls = _listen_service(hass, "switch", "turn_on")
    controller = ChargerController(
        hass,
        {
            "charger_switch": "switch.slow_wallbox",
            "command_confirmation_minutes": 10,
        },
        "entry-slow",
    )
    for index in range(3):
        await controller.async_apply(
            should_charge=True,
            current_a=None,
            phases=None,
            stop_manual=False,
            allow_commands=True,
        )
        if index < 2:
            freezer.tick(timedelta(minutes=10))
            async_fire_time_changed(hass)
    assert len([call for call in calls if call.get("entity_id") == "switch.slow_wallbox"]) == 3
    freezer.tick(timedelta(minutes=10))
    async_fire_time_changed(hass)
    await controller.async_apply(
        should_charge=True,
        current_a=None,
        phases=None,
        stop_manual=False,
        allow_commands=True,
    )
    assert len([call for call in calls if call.get("entity_id") == "switch.slow_wallbox"]) == 3
    assert controller.unconfirmed is True
