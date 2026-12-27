"""Home location and charger connection detection."""

from __future__ import annotations

from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State


def zone_state_name(home_zone: str) -> str:
    """Return the tracker state that means the car is in the home zone."""
    if "." in home_zone:
        return home_zone.split(".", 1)[1]
    return home_zone


def _usable(state: State | None) -> bool:
    return state is not None and state.state not in {STATE_UNAVAILABLE, STATE_UNKNOWN, None}


def is_car_home(hass: HomeAssistant, location_entity: str | None, home_zone: str) -> bool:
    """Return True when the location entity reports the home zone."""
    if not location_entity:
        return False
    state = hass.states.get(location_entity)
    if not _usable(state):
        return False
    expected = zone_state_name(home_zone)
    return state.state == expected or state.state == home_zone


def is_car_connected(
    hass: HomeAssistant,
    *,
    connection_sensor: str | None,
    connected_states: list[str] | str | None,
    at_home: bool,
) -> bool:
    """Return True when the car is connected to the charger."""
    if not connection_sensor:
        return at_home
    state = hass.states.get(connection_sensor)
    if not _usable(state):
        return False
    domain = connection_sensor.split(".", 1)[0]
    if domain == "binary_sensor":
        return state.state == STATE_ON
    allowed = connected_states or []
    if isinstance(allowed, str):
        allowed = [part.strip() for part in allowed.split(",") if part.strip()]
    return state.state.casefold() in {item.casefold() for item in allowed}


def car_timer_active(hass: HomeAssistant, timer_entity: str | None) -> bool:
    """Return True when an optional car charge timer is on."""
    if not timer_entity:
        return False
    state = hass.states.get(timer_entity)
    if not _usable(state):
        return False
    return state.state in {STATE_ON, "true", "enabled", "active"}
