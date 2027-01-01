"""Shared fixtures for ChargePlan tests."""

from __future__ import annotations

import logging
from collections.abc import Generator
from datetime import datetime, timedelta
from typing import Any

import pytest
from custom_components.chargeplan.const import DOMAIN
from homeassistant.components.button import ButtonEntity
from homeassistant.components.climate import ClimateEntity
from homeassistant.components.climate.const import ClimateEntityFeature, HVACMode
from homeassistant.components.number import NumberEntity
from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant, SupportsResponse
from homeassistant.helpers.entity_component import DATA_INSTANCES, EntityComponent
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

_LOGGER = logging.getLogger(__name__)

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> Generator[None]:
    """Enable custom integrations in every test."""
    yield


BASE_CONFIG: dict[str, Any] = {
    "car_name": "Car A",
    "soc_sensor": "sensor.car_a_soc",
    "battery_capacity_kwh": 60,
    "location_entity": "device_tracker.car_a",
    "home_zone": "zone.home",
    "connection_sensor": "binary_sensor.car_a_plugged",
    "charger_switch": "switch.wallbox",
    "charger_power_sensor": "sensor.wallbox_power",
    "charger_current_entity": "number.wallbox_current",
    "phases": 3,
    "voltage": 230,
    "charging_efficiency": 0.9,
    "price_sensor": "sensor.zonneplan_price",
    "price_adapter": "zonneplan",
    "negative_price_cap_soc": 100,
    "failsafe_safety_window_hours": 6,
    "calendar_entity": "calendar.ev",
    "calendar_keyword": "Car A",
    "lookahead_days": 7,
    "all_day_deadline_time": "08:00:00",
    "fallback_behavior": "idle",
    "fallback_min_soc": 50,
    "calendar_refresh_minutes": 15,
    "p1_net_power_sensor": "sensor.p1_net",
    "solar_start_threshold_w": 1400,
    "solar_stop_threshold_w": 1200,
    "solar_min_on_seconds": 0,
    "solar_min_off_seconds": 0,
    "solar_smoothing_samples": 1,
    "phase_switch_cooldown_seconds": 0,
    "precondition_lead_minutes": 20,
}


def hourly_forecast(start: datetime, prices: list[float]) -> list[dict[str, Any]]:
    """Build a Zonneplan-style forecast with tax-included amounts."""
    forecast = []
    for index, price in enumerate(prices):
        slot_start = start + timedelta(hours=index)
        forecast.append(
            {
                "datetime": slot_start.isoformat(),
                "price_tax_included": {"amount": int(price * 1e7)},
            }
        )
    return forecast


class FakeSwitch(SwitchEntity):
    """A real switch entity that service calls can target."""

    _attr_should_poll = False

    def __init__(self, entity_id: str, is_on: bool = False) -> None:
        self.entity_id = entity_id
        self._attr_unique_id = entity_id
        self._attr_name = entity_id.split(".", 1)[1]
        self._attr_is_on = is_on

    def turn_on(self, **kwargs: Any) -> None:
        self._attr_is_on = True

    def turn_off(self, **kwargs: Any) -> None:
        self._attr_is_on = False

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._attr_is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._attr_is_on = False
        self.async_write_ha_state()


class FakeNumber(NumberEntity):
    """A real number entity that service calls can target."""

    _attr_should_poll = False
    _attr_native_min_value = 6
    _attr_native_max_value = 16
    _attr_native_step = 1

    def __init__(self, entity_id: str, value: float = 16) -> None:
        self.entity_id = entity_id
        self._attr_unique_id = entity_id
        self._attr_name = entity_id.split(".", 1)[1]
        self._attr_native_value = value

    async def async_set_native_value(self, value: float) -> None:
        self._attr_native_value = value
        self.async_write_ha_state()


class FakeClimate(ClimateEntity):
    """A real climate entity for preconditioning tests."""

    _attr_should_poll = False
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
    _attr_supported_features = ClimateEntityFeature.TURN_ON | ClimateEntityFeature.TURN_OFF
    _attr_temperature_unit = "°C"

    def __init__(self, entity_id: str) -> None:
        self.entity_id = entity_id
        self._attr_unique_id = entity_id
        self._attr_name = entity_id.split(".", 1)[1]
        self._attr_hvac_mode = HVACMode.OFF

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        self._attr_hvac_mode = hvac_mode
        self.async_write_ha_state()

    async def async_turn_on(self) -> None:
        self._attr_hvac_mode = HVACMode.HEAT
        self.async_write_ha_state()

    async def async_turn_off(self) -> None:
        self._attr_hvac_mode = HVACMode.OFF
        self.async_write_ha_state()


class FakeButton(ButtonEntity):
    """A real button entity for preconditioning tests."""

    _attr_should_poll = False

    def __init__(self, entity_id: str, calls: list[str]) -> None:
        self.entity_id = entity_id
        self._attr_unique_id = entity_id
        self._attr_name = entity_id.split(".", 1)[1]
        self._calls = calls

    async def async_press(self) -> None:
        self._calls.append(self.entity_id)


async def _async_component(hass: HomeAssistant, domain: str) -> EntityComponent:
    """Return or create an entity component for a domain."""
    if domain not in hass.config.components:
        await async_setup_component(hass, domain, {})
    component = hass.data.get(DATA_INSTANCES, {}).get(domain)
    if component is None:
        component = EntityComponent(_LOGGER, domain, hass)
        await component.async_setup({})
    return component


async def async_add_fake_entities(
    hass: HomeAssistant,
    *,
    charger_on: bool = False,
    extra_switches: list[str] | None = None,
    extra_numbers: list[str] | None = None,
    climates: list[str] | None = None,
    buttons: list[str] | None = None,
    button_calls: list[str] | None = None,
) -> None:
    """Add controllable fake entities used as charger and preconditioning targets."""
    switch_component = await _async_component(hass, "switch")
    number_component = await _async_component(hass, "number")
    switches = [FakeSwitch("switch.wallbox", charger_on)]
    for entity_id in extra_switches or []:
        switches.append(FakeSwitch(entity_id, False))
    await switch_component.async_add_entities(switches)
    numbers = [FakeNumber("number.wallbox_current", 16)]
    for entity_id in extra_numbers or []:
        numbers.append(FakeNumber(entity_id, 80))
    await number_component.async_add_entities(numbers)
    if climates:
        climate_component = await _async_component(hass, "climate")
        await climate_component.async_add_entities([FakeClimate(entity_id) for entity_id in climates])
    if buttons:
        button_component = await _async_component(hass, "button")
        calls = button_calls if button_calls is not None else []
        await button_component.async_add_entities(
            [FakeButton(entity_id, calls) for entity_id in buttons]
        )
    await hass.async_block_till_done()


async def async_setup_base_entities(
    hass: HomeAssistant,
    *,
    soc: float = 40,
    location: str = "home",
    plugged: str = "on",
    charger: str = "off",
    price: float = 0.25,
    prices: list[float] | None = None,
    now: datetime | None = None,
) -> None:
    """Create the entities required by a typical config entry."""
    now = now or dt_util.now()
    start = now.replace(minute=0, second=0, microsecond=0)
    hass.states.async_set("sensor.car_a_soc", str(soc), {"unit_of_measurement": "%"})
    hass.states.async_set("device_tracker.car_a", location)
    hass.states.async_set("zone.home", "0")
    hass.states.async_set("binary_sensor.car_a_plugged", plugged)
    hass.states.async_set("sensor.wallbox_power", "0", {"unit_of_measurement": "W"})
    hass.states.async_set(
        "sensor.zonneplan_price",
        str(price),
        {
            "forecast": hourly_forecast(
                start, prices or [0.30, 0.10, 0.20, 0.40, 0.15, 0.35, 0.25, 0.22]
            ),
            "unit_of_measurement": "EUR/kWh",
        },
    )
    hass.states.async_set("calendar.ev", "off")
    hass.states.async_set("sensor.p1_net", "500", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.car_b_soc", "50", {"unit_of_measurement": "%"})
    hass.states.async_set("device_tracker.car_b", "not_home")
    hass.states.async_set("binary_sensor.car_b_plugged", "off")
    await async_add_fake_entities(hass, charger_on=charger == "on")


def register_core_services(hass: HomeAssistant, events: list[dict[str, Any]] | None = None) -> dict[str, list]:
    """Register the calendar get_events service used by the parser."""
    calls: dict[str, list] = {
        "switch_on": [],
        "switch_off": [],
        "number": [],
        "climate_on": [],
        "climate_off": [],
        "button": [],
    }

    async def _get_events(call):
        entity_id = call.data.get("entity_id")
        if isinstance(entity_id, list):
            entity_id = entity_id[0]
        return {entity_id: {"events": events or []}}

    if not hass.services.has_service("calendar", "get_events"):
        hass.services.async_register(
            "calendar",
            "get_events",
            _get_events,
            supports_response=SupportsResponse.ONLY,
        )
    return calls


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """Return a mock config entry."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Car A",
        data=BASE_CONFIG,
        unique_id="sensor.car_a_soc|switch.wallbox",
    )
