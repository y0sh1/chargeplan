"""Preconditioning window calculation and entity control."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)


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


class PreconditioningController:
    """Start or stop the configured preconditioning entity."""

    def __init__(self) -> None:
        self.started_by_us = False
        self.button_pressed_for: datetime | None = None

    async def async_start(
        self,
        hass: HomeAssistant,
        entity_id: str | None,
        window_end: datetime | None,
    ) -> None:
        """Turn on a switch/climate entity or press a button once per window."""
        if not entity_id:
            return
        domain = entity_id.split(".", 1)[0]
        if domain == "button":
            if self.button_pressed_for == window_end:
                return
            await hass.services.async_call(
                "button", "press", {"entity_id": entity_id}, blocking=True
            )
            self.button_pressed_for = window_end
            self.started_by_us = True
            return
        if domain == "climate":
            await hass.services.async_call(
                "climate",
                "set_hvac_mode",
                {"entity_id": entity_id, "hvac_mode": "heat"},
                blocking=True,
            )
            self.started_by_us = True
            return
        if domain == "switch":
            await hass.services.async_call(
                "switch", "turn_on", {"entity_id": entity_id}, blocking=True
            )
            self.started_by_us = True

    async def async_stop(self, hass: HomeAssistant, entity_id: str | None) -> None:
        """Turn off a switch or climate entity only if this integration started it."""
        if not entity_id or not self.started_by_us:
            self.button_pressed_for = None
            return
        domain = entity_id.split(".", 1)[0]
        try:
            if domain == "climate":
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
