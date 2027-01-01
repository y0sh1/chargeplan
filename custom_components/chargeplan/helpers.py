"""Shared helpers for reading Home Assistant entity state."""

from __future__ import annotations

from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State

MISSING_STATES = {STATE_UNAVAILABLE, STATE_UNKNOWN, None, ""}


def state_is_missing(state: State | None) -> bool:
    """Return True when a state is missing, unavailable, or unknown."""
    return state is None or state.state in MISSING_STATES


def entity_is_missing(hass: HomeAssistant, entity_id: str | None) -> bool:
    """Return True when an entity id is empty or its state is missing."""
    if not entity_id:
        return True
    return state_is_missing(hass.states.get(entity_id))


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
    if state_is_missing(state):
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


def price_currency(hass: HomeAssistant, entity_id: str | None) -> str:
    """Return the ISO currency of a price sensor, or the Home Assistant currency."""
    state = hass.states.get(entity_id) if entity_id else None
    if state is not None:
        for key in ("currency", "currency_code"):
            raw = state.attributes.get(key)
            code = _currency_code(raw)
            if code:
                return code
        for key in ("unit_of_measurement", "unit"):
            code = _currency_code(state.attributes.get(key))
            if code:
                return code
    return str(hass.config.currency)


def _currency_code(value: Any) -> str | None:
    """Return a three-letter currency code from a unit or attribute."""
    if value is None:
        return None
    text = str(value).strip().upper().replace("€", "EUR")
    if not text:
        return None
    token = text.split("/", 1)[0].split()[0]
    if len(token) == 3 and token.isalpha():
        return token
    return None


def split_csv(value: str | list[str] | None) -> list[str]:
    """Normalize a comma-separated string or list."""
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [part.strip() for part in str(value).split(",") if part.strip()]
