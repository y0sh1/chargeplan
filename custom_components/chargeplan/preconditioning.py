"""Preconditioning window calculation and entity control."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

HVAC_TURN_ON = "turn_on"
PRECONDITION_HVAC_MODES = ("turn_on", "auto", "heat_cool", "heat", "cool")


@dataclass(slots=True)
class PreconditionWindow:
    """Active or inactive preconditioning window."""

    active: bool
    start: datetime | None
    end: datetime | None


def compute_window(
    deadline: datetime | None,
    lead_time: timedelta,
    now: datetime,
) -> PreconditionWindow:
    """Window starts lead_time before the event end time and ends at that time."""
    if deadline is None:
        return PreconditionWindow(False, None, None)
    start = deadline - lead_time
    return PreconditionWindow(start <= now < deadline, start, deadline)


def should_precondition(
    *,
    enabled: bool,
    window_active: bool,
    keyword_configured: bool,
    keyword_match: bool,
    at_home: bool,
    connected: bool,
    owns_charger: bool,
) -> bool:
    """Return True when preconditioning is allowed to run now."""
    if not enabled or not window_active or not at_home or not connected or not owns_charger:
        return False
    if keyword_configured and not keyword_match:
        return False
    return True


def _climate_is_active(state: str | None) -> bool:
    return state not in {None, STATE_OFF, STATE_UNAVAILABLE, STATE_UNKNOWN, "unknown"}


class PreconditioningController:
    """Start or stop the configured preconditioning entity."""

    def __init__(self) -> None:
        self.started_by_us = False
        self.started_for: datetime | None = None
        self.started_entity: str | None = None
        self.button_pressed_for: datetime | None = None

    async def async_start(
        self,
        hass: HomeAssistant,
        entity_id: str | None,
        window_end: datetime | None,
        hvac_mode: str = HVAC_TURN_ON,
    ) -> None:
        """Turn on a switch/climate entity or press a button once per window."""
        if not entity_id:
            return
        if self.started_for == window_end and self.started_entity == entity_id:
            return
        domain = entity_id.split(".", 1)[0]
        try:
            if domain == "button":
                if self.button_pressed_for == window_end:
                    return
                await hass.services.async_call(
                    "button", "press", {"entity_id": entity_id}, blocking=True
                )
                self.button_pressed_for = window_end
                self.started_by_us = True
                self.started_for = window_end
                self.started_entity = entity_id
                return
            if domain == "climate":
                await self._async_start_climate(hass, entity_id, hvac_mode)
                self.started_for = window_end
                self.started_entity = entity_id
                return
            if domain == "switch":
                state = hass.states.get(entity_id)
                if state is not None and state.state == STATE_ON:
                    self.started_by_us = False
                    self.started_for = window_end
                    self.started_entity = entity_id
                    return
                await hass.services.async_call(
                    "switch", "turn_on", {"entity_id": entity_id}, blocking=True
                )
                self.started_by_us = True
                self.started_for = window_end
                self.started_entity = entity_id
        except Exception:  # noqa: BLE001
            _LOGGER.warning(
                "Failed to start preconditioning entity %s", entity_id, exc_info=True
            )

    async def _async_start_climate(
        self, hass: HomeAssistant, entity_id: str, hvac_mode: str
    ) -> None:
        state = hass.states.get(entity_id)
        if state is not None and _climate_is_active(state.state):
            self.started_by_us = False
            return
        supported = []
        if state is not None:
            supported = list(state.attributes.get("hvac_modes") or [])
        mode = hvac_mode or HVAC_TURN_ON
        if mode != HVAC_TURN_ON and supported and mode not in supported:
            _LOGGER.warning(
                "Climate %s does not support hvac mode %s; using climate.turn_on",
                entity_id,
                mode,
            )
            mode = HVAC_TURN_ON
        if mode == HVAC_TURN_ON:
            await hass.services.async_call(
                "climate", "turn_on", {"entity_id": entity_id}, blocking=True
            )
        else:
            await hass.services.async_call(
                "climate",
                "set_hvac_mode",
                {"entity_id": entity_id, "hvac_mode": mode},
                blocking=True,
            )
        self.started_by_us = True

    async def async_stop(self, hass: HomeAssistant, entity_id: str | None) -> None:
        """Turn off a switch or climate entity only if this integration started it."""
        if not entity_id or not self.started_by_us:
            self.button_pressed_for = None
            self.started_for = None
            self.started_entity = None
            return
        domain = entity_id.split(".", 1)[0]
        try:
            if domain == "climate":
                try:
                    await hass.services.async_call(
                        "climate", "turn_off", {"entity_id": entity_id}, blocking=True
                    )
                except Exception:  # noqa: BLE001
                    await hass.services.async_call(
                        "climate",
                        "set_hvac_mode",
                        {"entity_id": entity_id, "hvac_mode": "off"},
                        blocking=True,
                    )
            elif domain == "switch":
                state = hass.states.get(entity_id)
                if state is None or state.state == STATE_ON:
                    await hass.services.async_call(
                        "switch", "turn_off", {"entity_id": entity_id}, blocking=True
                    )
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Failed to stop preconditioning entity %s", entity_id, exc_info=True)
        self.started_by_us = False
        self.button_pressed_for = None
        self.started_for = None
        self.started_entity = None
