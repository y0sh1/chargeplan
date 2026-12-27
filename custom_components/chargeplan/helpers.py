"""Shared helpers for reading Home Assistant entity state."""

from __future__ import annotations

from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State


def merged_config(entry) -> dict[str, Any]:
    """Return config entry data overlaid with options."""
    data = dict(entry.data)
    data.update(entry.options)
    return {key: value for key, value in data.items() if value not in ("", None)}


def get_state(hass: HomeAssistant, entity_id: str | None) -> State | None:
    """Return a usable entity state."""
    if not entity_id:
        return None
    state = hass.states.get(entity_id)
    if state is None or state.state in {STATE_UNAVAILABLE, STATE_UNKNOWN}:
        return None
    return state


def state_float(hass: HomeAssistant, entity_id: str | None) -> float | None:
    """Return an entity state as float."""
    state = get_state(hass, entity_id)
    if state is None:
        return None
    try:
        return float(state.state)
    except (TypeError, ValueError):
        return None


def power_w(hass: HomeAssistant, entity_id: str | None) -> float | None:
    """Return a power sensor value converted to watts."""
    state = get_state(hass, entity_id)
    if state is None:
        return None
    try:
        value = float(state.state)
    except (TypeError, ValueError):
        return None
    unit = str(state.attributes.get("unit_of_measurement") or "W").lower()
    if unit == "kw":
        return value * 1000.0
    return value


def split_csv(value: str | list[str] | None) -> list[str]:
    """Normalize a comma-separated string or list."""
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [part.strip() for part in str(value).split(",") if part.strip()]
