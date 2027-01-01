"""Behavioural checks for review rules that need Home Assistant."""

from __future__ import annotations

import re
from pathlib import Path

from custom_components.chargeplan.const import DOMAIN
from custom_components.chargeplan.diagnostics import (
    TO_REDACT,
    async_get_config_entry_diagnostics,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.conftest import BASE_CONFIG, async_setup_base_entities, register_core_services
from tests.test_hacs_review_regressions import SaveCounter, _listen_service

ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = ROOT / "custom_components" / "chargeplan"

# Identifying config/option keys must be redacted. Everything else is allow-listed.
IDENTIFYING_KEYS = {
    "title",
    "car_name",
    "location_entity",
    "home_zone",
    "calendar_entity",
    "calendar_keyword",
    "soc_sensor",
    "connection_sensor",
    "charger_switch",
    "charger_power_sensor",
    "charger_current_entity",
    "phase_mode_entity",
    "price_sensor",
    "car_charge_limit_entity",
    "car_charge_timer_entity",
    "p1_net_power_sensor",
    "p1_import_power_sensor",
    "p1_export_power_sensor",
    "pv_power_sensor",
    "precondition_entity",
    "precondition_keyword",
}
ALLOWLIST_KEYS = {
    "battery_capacity_kwh",
    "connected_states",
    "phases",
    "voltage",
    "charging_efficiency",
    "phase_1_value",
    "phase_3_value",
    "stop_manual_charging",
    "price_adapter",
    "generic_attribute",
    "generic_start_field",
    "generic_end_field",
    "generic_price_field",
    "generic_price_multiplier",
    "negative_price_cap_soc",
    "failsafe_safety_window_hours",
    "boost_target_soc",
    "lookahead_days",
    "all_day_deadline_time",
    "fallback_behavior",
    "fallback_min_soc",
    "calendar_refresh_minutes",
    "solar_start_threshold_w",
    "solar_stop_threshold_w",
    "solar_min_on_seconds",
    "solar_min_off_seconds",
    "solar_smoothing_samples",
    "phase_switch_cooldown_seconds",
    "precondition_lead_minutes",
    "precondition_max_minutes",
    "precondition_hvac_mode",
    "command_confirmation_minutes",
    "top_off_hold_soc",
    "top_off_ready_before_minutes",
    "top_off_buffer_minutes",
    "top_off_min_lead_minutes",
    "top_off_taper_start_soc",
    "top_off_taper_power_factor",
    "last_notified_feature",
    "max_current",
}


def _const_keys() -> set[str]:
    text = (INTEGRATION / "const.py").read_text(encoding="utf-8")
    return set(re.findall(r'^CONF_[A-Z0-9_]+ = "([^"]+)"', text, flags=re.MULTILINE))


def _store_suffixes() -> set[str]:
    suffixes: set[str] = set()
    pattern = re.compile(r'f"\{DOMAIN\}\.\{[^}]+\}\.([a-z_]+)"')
    for path in INTEGRATION.rglob("*.py"):
        suffixes.update(pattern.findall(path.read_text(encoding="utf-8")))
    return suffixes


async def _setup(hass: HomeAssistant, **extra) -> MockConfigEntry:
    register_core_services(hass, events=[])
    await async_setup_base_entities(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Secret Car",
        data={**BASE_CONFIG, **extra},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def test_every_config_key_is_redacted_or_allowlisted() -> None:
    keys = _const_keys() | {"max_current"}
    classified = IDENTIFYING_KEYS | ALLOWLIST_KEYS
    missing = sorted(keys - classified)
    extra = sorted(classified - keys - {"title"})
    assert missing == [], f"unclassified config keys: {missing}"
    assert extra == [], f"allow-list or identifying set has unknown keys: {extra}"
    assert IDENTIFYING_KEYS <= TO_REDACT


async def test_diagnostics_redact_every_identifying_config_value(
    hass: HomeAssistant,
) -> None:
    sentinels = {
        "car_charge_limit_entity": "number.secret_limit",
        "car_charge_timer_entity": "switch.secret_timer",
        "precondition_entity": "climate.secret_cabin",
        "precondition_keyword": "SecretKeyword",
        "phase_mode_entity": "select.secret_phase",
        "p1_import_power_sensor": "sensor.secret_import",
        "p1_export_power_sensor": "sensor.secret_export",
        "pv_power_sensor": "sensor.secret_pv",
        "calendar_keyword": "SecretKeyword",
    }
    hass.states.async_set("number.secret_limit", "80")
    hass.states.async_set("switch.secret_timer", "off")
    hass.states.async_set("climate.secret_cabin", "off")
    hass.states.async_set("select.secret_phase", "3")
    hass.states.async_set("sensor.secret_import", "0")
    hass.states.async_set("sensor.secret_export", "0")
    hass.states.async_set("sensor.secret_pv", "0")
    entry = await _setup(hass, **sentinels)
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    dumped = str(diagnostics)
    assert diagnostics["entry"]["title"] == "**REDACTED**"
    for key in IDENTIFYING_KEYS:
        if key == "title":
            continue
        value = {**entry.data, **entry.options}.get(key)
        if value in (None, ""):
            continue
        assert diagnostics["entry"]["data"].get(key) == "**REDACTED**", key
        assert str(value) not in dumped, key


async def test_remove_entry_deletes_every_store_the_integration_creates(
    hass: HomeAssistant,
) -> None:
    suffixes = _store_suffixes()
    assert suffixes == {"charger", "limit", "preconditioning"}
    entry = await _setup(hass)
    entry_id = entry.entry_id
    stores = {
        suffix: Store(hass, 1, f"{DOMAIN}.{entry_id}.{suffix}") for suffix in suffixes
    }
    for store in stores.values():
        await store.async_save({"probe": True})
    assert await hass.config_entries.async_remove(entry_id)
    await hass.async_block_till_done()
    for suffix, store in stores.items():
        assert await store.async_load() is None, suffix
        path = Path(hass.config.path(".storage", f"{DOMAIN}.{entry_id}.{suffix}"))
        assert not path.exists(), suffix


async def test_idle_coordinator_refreshes_do_not_save_stores_or_resend_commands(
    hass: HomeAssistant,
) -> None:
    entry = await _setup(hass, stop_manual_charging=True)
    coordinator = entry.runtime_data
    saves = {
        "charger": SaveCounter(),
        "limit": SaveCounter(),
        "preconditioning": SaveCounter(),
    }
    saves["charger"].attach(coordinator._charger._store)
    saves["limit"].attach(coordinator._limit_store)
    assert coordinator._precondition._store is not None
    saves["preconditioning"].attach(coordinator._precondition._store)
    switch_calls = _listen_service(hass, "switch", "turn_on")
    off_calls = _listen_service(hass, "switch", "turn_off")
    number_calls = _listen_service(hass, "number", "set_value")
    before = {name: counter.count for name, counter in saves.items()}
    for _ in range(5):
        await coordinator.async_refresh()
        await hass.async_block_till_done()
    assert {name: counter.count for name, counter in saves.items()} == before
    assert [call for call in switch_calls if call.get("entity_id") == "switch.wallbox"] == []
    assert [call for call in off_calls if call.get("entity_id") == "switch.wallbox"] == []
    assert number_calls == []


async def test_slow_climate_start_is_sent_once_across_repeated_cycles(
    hass: HomeAssistant,
) -> None:
    from tests.conftest import _async_component
    from tests.test_hacs_review_regressions import SlowClimate

    climate_component = await _async_component(hass, "climate")
    await climate_component.async_add_entities([SlowClimate("climate.slow_car")])
    await hass.async_block_till_done()
    calls = _listen_service(hass, "climate", "turn_on")
    from custom_components.chargeplan.preconditioning import PreconditioningController
    from homeassistant.util import dt as dt_util

    controller = PreconditioningController()
    deadline = dt_util.parse_datetime("2026-06-02T08:00:00+00:00")
    for _ in range(5):
        await controller.async_start(hass, "climate.slow_car", deadline)
    await hass.async_block_till_done()
    assert hass.states.get("climate.slow_car").state == "off"
    assert len(calls) == 1


async def test_person_in_zones_counts_as_home(hass: HomeAssistant) -> None:
    from custom_components.chargeplan.presence import is_car_home

    hass.states.async_set("zone.werkplaats", "0", {"friendly_name": "Werkplaats"})
    hass.states.async_set(
        "person.driver",
        "not_home",
        {"in_zones": ["zone.werkplaats"]},
    )
    assert is_car_home(hass, "person.driver", "zone.werkplaats") is True
    hass.states.async_set("person.driver", "not_home", {"in_zones": ["zone.home"]})
    assert is_car_home(hass, "person.driver", "zone.werkplaats") is False
