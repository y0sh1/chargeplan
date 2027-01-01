"""Home location and charger connection detection."""

from __future__ import annotations

from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant, State

from .helpers import state_is_missing


def zone_entity_id(home_zone: str) -> str:
    """Return the zone entity id for a configured home zone."""
    if "." in home_zone:
        return home_zone
    return f"zone.{home_zone}"


def zone_match_names(hass: HomeAssistant, home_zone: str) -> set[str]:
    """Return tracker states that mean the car is in the configured zone."""
    entity_id = zone_entity_id(home_zone)
    object_id = entity_id.split(".", 1)[1]
    names = {home_zone, object_id}
    if entity_id == "zone.home":
        names.add("home")
    zone = hass.states.get(entity_id)
    if zone is not None:
        friendly = zone.attributes.get("friendly_name")
        if friendly:
            names.add(str(friendly))
        # Some trackers report the zone entity name rather than the object id.
        if zone.name:
            names.add(str(zone.name))
    return names


def _usable(state: State | None) -> bool:
    return not state_is_missing(state)


def observe_car_home(
    hass: HomeAssistant, location_entity: str | None, home_zone: str
) -> bool | None:
    """Return home/away, or None when the location cannot be read."""
    if not location_entity:
        return False
    state = hass.states.get(location_entity)
    if not _usable(state):
        return None
    return is_car_home(hass, location_entity, home_zone)


def is_car_home(hass: HomeAssistant, location_entity: str | None, home_zone: str) -> bool:
    """Return True when the location entity reports the configured home zone."""
    if not location_entity:
        return False
    state = hass.states.get(location_entity)
    if not _usable(state):
        return False
    entity_id = zone_entity_id(home_zone)
    in_zones = state.attributes.get("in_zones")
    if isinstance(in_zones, (list, tuple, set)) and entity_id in in_zones:
        return True
    expected = {name.casefold() for name in zone_match_names(hass, home_zone)}
    return state.state.casefold() in expected


def observe_car_connected(
    hass: HomeAssistant,
    *,
    connection_sensor: str | None,
    connected_states: list[str] | str | None,
    at_home: bool,
) -> bool | None:
    """Return connected/unplugged, or None when the sensor cannot be read."""
    if not connection_sensor:
        return at_home
    state = hass.states.get(connection_sensor)
    if not _usable(state):
        return None
    return is_car_connected(
        hass,
        connection_sensor=connection_sensor,
        connected_states=connected_states,
        at_home=at_home,
    )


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
