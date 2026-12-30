"""Preconditioning window calculation and entity control."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

HVAC_TURN_ON = "turn_on"
PRECONDITION_HVAC_MODES = ("turn_on", "auto", "heat_cool", "heat", "cool")
STORAGE_VERSION = 1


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


def _parse_stored_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    return dt_util.parse_datetime(str(value))


class PreconditioningController:
    """Start or stop the configured preconditioning entity."""

    def __init__(
        self, hass: HomeAssistant | None = None, entry_id: str | None = None
    ) -> None:
        self.started_by_us = False
        self.started_for: datetime | None = None
        self.started_entity: str | None = None
        self.button_pressed_for: datetime | None = None
        self._store: Store[dict[str, Any]] | None = None
        if hass is not None and entry_id:
            self._store = Store(
                hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}.preconditioning"
            )

    async def async_load(self) -> None:
        """Restore ownership saved before a restart or reload."""
        if self._store is None:
            return
        data = await self._store.async_load() or {}
        self.started_by_us = bool(data.get("started_by_us"))
        self.started_entity = data.get("started_entity")
        self.started_for = _parse_stored_datetime(data.get("started_for"))
        self.button_pressed_for = _parse_stored_datetime(data.get("button_pressed_for"))

    async def _async_save(self) -> None:
        if self._store is None:
            return
        await self._store.async_save(
            {
                "started_by_us": self.started_by_us,
                "started_entity": self.started_entity,
                "started_for": self.started_for.isoformat() if self.started_for else None,
                "button_pressed_for": (
                    self.button_pressed_for.isoformat()
                    if self.button_pressed_for
                    else None
                ),
            }
        )

    def _owns(self, entity_id: str) -> bool:
        return self.started_by_us and self.started_entity == entity_id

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
        if (
            self.started_by_us
            and self.started_entity
            and self.started_entity != entity_id
        ):
            await self.async_stop(hass, self.started_entity)
        domain = entity_id.split(".", 1)[0]
        owned = self._owns(entity_id)
        try:
            if domain == "button":
                if self.button_pressed_for == window_end and owned:
                    return
                if owned and self.started_for == window_end:
                    return
                await hass.services.async_call(
                    "button", "press", {"entity_id": entity_id}, blocking=True
                )
                self.button_pressed_for = window_end
                self.started_by_us = True
                self.started_for = window_end
                self.started_entity = entity_id
                await self._async_save()
                return
            if domain == "climate":
                await self._async_start_climate(
                    hass, entity_id, hvac_mode, window_end, owned
                )
                return
            if domain == "switch":
                state = hass.states.get(entity_id)
                if state is not None and state.state == STATE_ON:
                    if owned:
                        self.started_for = window_end
                        self.started_entity = entity_id
                        await self._async_save()
                        return
                    self.started_by_us = False
                    self.started_for = window_end
                    self.started_entity = entity_id
                    await self._async_save()
                    return
                await hass.services.async_call(
                    "switch", "turn_on", {"entity_id": entity_id}, blocking=True
                )
                self.started_by_us = True
                self.started_for = window_end
                self.started_entity = entity_id
                await self._async_save()
        except HomeAssistantError:
            _LOGGER.warning(
                "Failed to start preconditioning entity %s", entity_id, exc_info=True
            )

    async def _async_start_climate(
        self,
        hass: HomeAssistant,
        entity_id: str,
        hvac_mode: str,
        window_end: datetime | None,
        owned: bool,
    ) -> None:
        state = hass.states.get(entity_id)
        if state is not None and _climate_is_active(state.state):
            if owned:
                self.started_for = window_end
                self.started_entity = entity_id
                await self._async_save()
                return
            self.started_by_us = False
            self.started_for = window_end
            self.started_entity = entity_id
            await self._async_save()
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
        self.started_for = window_end
        self.started_entity = entity_id
        await self._async_save()

    async def async_stop(self, hass: HomeAssistant, entity_id: str | None) -> None:
        """Turn off a switch or climate entity only if this integration started it."""
        target = self.started_entity or entity_id
        if entity_id and self.started_entity and entity_id != self.started_entity:
            target = self.started_entity
        if not target or not self.started_by_us:
            self.button_pressed_for = None
            self.started_for = None
            self.started_entity = None
            self.started_by_us = False
            await self._async_save()
            return
        domain = target.split(".", 1)[0]
        try:
            if domain == "climate":
                try:
                    await hass.services.async_call(
                        "climate", "turn_off", {"entity_id": target}, blocking=True
                    )
                except HomeAssistantError:
                    await hass.services.async_call(
                        "climate",
                        "set_hvac_mode",
                        {"entity_id": target, "hvac_mode": "off"},
                        blocking=True,
                    )
            elif domain == "switch":
                state = hass.states.get(target)
                if state is None or state.state == STATE_ON:
                    await hass.services.async_call(
                        "switch", "turn_off", {"entity_id": target}, blocking=True
                    )
        except HomeAssistantError:
            _LOGGER.warning(
                "Failed to stop preconditioning entity %s", target, exc_info=True
            )
        self.started_by_us = False
        self.button_pressed_for = None
        self.started_for = None
        self.started_entity = None
        await self._async_save()
