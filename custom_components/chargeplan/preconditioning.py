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


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return dt_util.as_utc(value).isoformat()


def _same_instant(left: datetime | None, right: datetime | None) -> bool:
    if left is None or right is None:
        return left is right
    return dt_util.as_utc(left) == dt_util.as_utc(right)


class PreconditioningController:
    """Start or stop the configured preconditioning entity."""

    def __init__(
        self, hass: HomeAssistant | None = None, entry_id: str | None = None
    ) -> None:
        self.started_by_us = False
        self.started_for: datetime | None = None
        self.started_entity: str | None = None
        self.button_pressed_for: datetime | None = None
        self._attempted_for: datetime | None = None
        self._attempted_entity: str | None = None
        self._warned_unsupported: set[tuple[str, str]] = set()
        self._store: Store[dict[str, Any]] | None = None
        self._saved: dict[str, Any] | None = None
        if hass is not None and entry_id:
            self._store = Store(
                hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}.preconditioning"
            )

    def _snapshot(self) -> dict[str, Any]:
        return {
            "started_by_us": self.started_by_us,
            "started_entity": self.started_entity,
            "started_for": _iso(self.started_for),
            "button_pressed_for": _iso(self.button_pressed_for),
        }

    async def async_load(self) -> None:
        """Restore ownership saved before a restart or reload."""
        if self._store is None:
            return
        data = await self._store.async_load() or {}
        self.started_by_us = bool(data.get("started_by_us"))
        self.started_entity = data.get("started_entity")
        self.started_for = _parse_stored_datetime(data.get("started_for"))
        self.button_pressed_for = _parse_stored_datetime(data.get("button_pressed_for"))
        self._saved = self._snapshot()

    async def _async_save(self) -> None:
        if self._store is None:
            return
        data = self._snapshot()
        if data == self._saved:
            return
        await self._store.async_save(data)
        self._saved = data

    def _owns(self, entity_id: str) -> bool:
        return self.started_by_us and self.started_entity == entity_id

    def _window_handled(self, entity_id: str) -> bool:
        if self.started_for is not None and self.started_entity == entity_id:
            return True
        return (
            self._attempted_for is not None
            and self._attempted_entity == entity_id
        )

    async def _async_mark_window(
        self, entity_id: str, window_end: datetime | None, *, persist: bool
    ) -> None:
        self._attempted_for = window_end
        self._attempted_entity = entity_id
        if persist:
            self.started_for = window_end
            self.started_entity = entity_id
            await self._async_save()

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
        if self._window_handled(entity_id):
            if self.started_for is not None and not _same_instant(
                self.started_for, window_end
            ):
                self.started_for = window_end
                if entity_id.split(".", 1)[0] == "button":
                    self.button_pressed_for = window_end
                await self._async_save()
            elif self._attempted_for is not None and not _same_instant(
                self._attempted_for, window_end
            ):
                self._attempted_for = window_end
            return
        domain = entity_id.split(".", 1)[0]
        owned = self._owns(entity_id)
        try:
            if domain == "button":
                if self.button_pressed_for == window_end and owned:
                    await self._async_mark_window(entity_id, window_end, persist=True)
                    return
                if owned and _same_instant(self.started_for, window_end):
                    await self._async_mark_window(entity_id, window_end, persist=True)
                    return
                await hass.services.async_call(
                    "button", "press", {"entity_id": entity_id}, blocking=True
                )
                self.button_pressed_for = window_end
                self.started_by_us = True
                await self._async_mark_window(entity_id, window_end, persist=True)
                return
            if domain == "climate":
                await self._async_start_climate(
                    hass, entity_id, hvac_mode, window_end, owned
                )
                return
            if domain == "switch":
                state = hass.states.get(entity_id)
                if state is not None and state.state == STATE_ON:
                    if not owned:
                        self.started_by_us = False
                    await self._async_mark_window(entity_id, window_end, persist=True)
                    return
                await hass.services.async_call(
                    "switch", "turn_on", {"entity_id": entity_id}, blocking=True
                )
                self.started_by_us = True
                await self._async_mark_window(entity_id, window_end, persist=True)
        except HomeAssistantError:
            _LOGGER.warning(
                "Failed to start preconditioning entity %s", entity_id, exc_info=True
            )
            await self._async_mark_window(entity_id, window_end, persist=False)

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
            if not owned:
                self.started_by_us = False
            await self._async_mark_window(entity_id, window_end, persist=True)
            return
        supported = []
        if state is not None:
            supported = list(state.attributes.get("hvac_modes") or [])
        mode = hvac_mode or HVAC_TURN_ON
        if mode != HVAC_TURN_ON and supported and mode not in supported:
            warning_key = (entity_id, mode)
            if warning_key not in self._warned_unsupported:
                _LOGGER.warning(
                    "Climate %s does not support hvac mode %s; using climate.turn_on",
                    entity_id,
                    mode,
                )
                self._warned_unsupported.add(warning_key)
            mode = HVAC_TURN_ON
        try:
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
        except HomeAssistantError:
            _LOGGER.warning(
                "Failed to start preconditioning entity %s", entity_id, exc_info=True
            )
            await self._async_mark_window(entity_id, window_end, persist=False)
            return
        self.started_by_us = True
        await self._async_mark_window(entity_id, window_end, persist=True)

    def _clear_runtime_state(self) -> bool:
        changed = bool(
            self.started_by_us
            or self.started_for is not None
            or self.started_entity is not None
            or self.button_pressed_for is not None
        )
        self.started_by_us = False
        self.button_pressed_for = None
        self.started_for = None
        self.started_entity = None
        self._attempted_for = None
        self._attempted_entity = None
        return changed

    async def async_stop(self, hass: HomeAssistant, entity_id: str | None) -> None:
        """Turn off a switch or climate entity only if this integration started it."""
        target = self.started_entity or entity_id
        if entity_id and self.started_entity and entity_id != self.started_entity:
            target = self.started_entity
        if not target or not self.started_by_us:
            if self._clear_runtime_state():
                await self._async_save()
            return
        domain = target.split(".", 1)[0]
        try:
            if domain == "climate":
                state = hass.states.get(target)
                if state is None or _climate_is_active(state.state):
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
        self._clear_runtime_state()
        await self._async_save()
