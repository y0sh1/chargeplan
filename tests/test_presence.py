"""Tests for home and connection detection."""

from __future__ import annotations

from custom_components.chargeplan.presence import (
    car_timer_active,
    is_car_connected,
    is_car_home,
)
from homeassistant.core import HomeAssistant


async def test_home_and_connection_detection(hass: HomeAssistant) -> None:
    hass.states.async_set("device_tracker.car_a", "home")
    hass.states.async_set("person.driver", "home")
    hass.states.async_set("binary_sensor.plug", "on")
    hass.states.async_set("sensor.charger_status", "Charging")
    hass.states.async_set("switch.car_timer", "on")

    assert is_car_home(hass, "device_tracker.car_a", "zone.home") is True
    assert is_car_home(hass, "person.driver", "zone.home") is True
    hass.states.async_set("device_tracker.car_a", "not_home")
    assert is_car_home(hass, "device_tracker.car_a", "zone.home") is False

    hass.states.async_set("zone.werkplaats", "0", {"friendly_name": "Werkplaats"})
    hass.states.async_set("device_tracker.car_a", "Werkplaats")
    assert is_car_home(hass, "device_tracker.car_a", "zone.werkplaats") is True
    hass.states.async_set("device_tracker.car_a", "Garage")
    assert is_car_home(hass, "device_tracker.car_a", "zone.werkplaats") is False

    assert (
        is_car_connected(
            hass, connection_sensor="binary_sensor.plug", connected_states=[], at_home=True
        )
        is True
    )
    assert (
        is_car_connected(
            hass,
            connection_sensor="sensor.charger_status",
            connected_states=["connected", "charging"],
            at_home=True,
        )
        is True
    )
    assert (
        is_car_connected(
            hass, connection_sensor=None, connected_states=None, at_home=True
        )
        is True
    )
    assert car_timer_active(hass, "switch.car_timer") is True
