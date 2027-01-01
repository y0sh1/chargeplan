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

from .command_confirm import ConfirmTracker, IntentIdentity, grace_period
from .const import DEFAULT_COMMAND_CONFIRMATION_MINUTES, DOMAIN
from .helpers import state_is_missing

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
        self.started_at: datetime | None = None
        self.started_entity: str | None = None
        self.button_pressed_for: datetime | None = None
        self.unconfirmed = False
        self._attempted_for: datetime | None = None
        self._attempted_entity: str | None = None
        self._warned_unsupported: set[tuple[str, str]] = set()
        self._confirm = ConfirmTracker()
        self._stop_confirm = ConfirmTracker()
        self._event_key: str | None = None
        self._failsafe_stopped = False
        self._failsafe_event: str | None = None
        self._start_error_logged = False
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
            "started_at": _iso(self.started_at),
            "button_pressed_for": _iso(self.button_pressed_for),
            "confirm": self._confirm.as_dict(),
            "stop_confirm": self._stop_confirm.as_dict(),
            "event_key": self._event_key,
            "failsafe_stopped": self._failsafe_stopped,
            "failsafe_event": self._failsafe_event,
        }

    async def async_load(self) -> None:
        """Restore ownership saved before a restart or reload."""
        if self._store is None:
            return
        data = await self._store.async_load() or {}
        self.started_by_us = bool(data.get("started_by_us"))
        self.started_entity = data.get("started_entity")
        self.started_for = _parse_stored_datetime(data.get("started_for"))
        self.started_at = _parse_stored_datetime(data.get("started_at"))
        self.button_pressed_for = _parse_stored_datetime(data.get("button_pressed_for"))
        self._confirm.load_dict(data.get("confirm") if isinstance(data.get("confirm"), dict) else None)
        self._stop_confirm.load_dict(
            data.get("stop_confirm") if isinstance(data.get("stop_confirm"), dict) else None
        )
        event_key = data.get("event_key")
        self._event_key = str(event_key) if event_key else None
        self._failsafe_stopped = bool(data.get("failsafe_stopped"))
        failsafe_event = data.get("failsafe_event")
        self._failsafe_event = str(failsafe_event) if failsafe_event else None
        self._saved = self._snapshot()

    async def async_remove_store(self) -> None:
        """Delete this entry's preconditioning store."""
        if self._store is not None:
            await self._store.async_remove()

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
        return self._attempted_for is not None and self._attempted_entity == entity_id

    async def _async_mark_window(
        self, entity_id: str, window_end: datetime | None, *, persist: bool
    ) -> None:
        self._attempted_for = window_end
        self._attempted_entity = entity_id
        if persist:
            self.started_for = window_end
            self.started_entity = entity_id
            await self._async_save()

    def _entity_in_requested_state(self, hass: HomeAssistant, entity_id: str) -> bool:
        domain = entity_id.split(".", 1)[0]
        state = hass.states.get(entity_id)
        if domain == "climate":
            return state is not None and _climate_is_active(state.state)
        if domain == "switch":
            return state is not None and state.state == STATE_ON
        return False

    def _flag_unconfirmed(self, entity_id: str) -> None:
        self.unconfirmed = True
        if not self._confirm.warning_logged:
            _LOGGER.warning(
                "Preconditioning entity %s did not confirm the start command after retries",
                entity_id,
            )
            self._confirm.warning_logged = True

    async def async_start(
        self,
        hass: HomeAssistant,
        entity_id: str | None,
        window_end: datetime | None,
        hvac_mode: str = HVAC_TURN_ON,
        grace_minutes: int = DEFAULT_COMMAND_CONFIRMATION_MINUTES,
        event_key: str | None = None,
    ) -> None:
        """Turn on a switch/climate entity or press a button once per window."""
        if not entity_id:
            return
        now = dt_util.now()
        if event_key and self._event_key and event_key != self._event_key:
            await self._async_adopt_event(hass, entity_id, event_key, window_end, now)
        elif event_key and self._failsafe_event and event_key != self._failsafe_event:
            self._failsafe_stopped = False
            self._failsafe_event = None
        if self._failsafe_stopped:
            return
        grace = grace_period(grace_minutes)
        if (
            self.started_by_us
            and self.started_entity
            and self.started_entity != entity_id
        ):
            await self.async_stop(hass, self.started_entity, grace_minutes)
        if self.started_entity and self.started_entity != entity_id:
            self._confirm.reset()
            self.unconfirmed = False
        # A moved window of the same event keeps the same identity. A new
        # calendar event, or a different entity, starts a fresh tracker.
        resolved_event = event_key or self._event_key or "window"
        if event_key:
            self._event_key = event_key
        identity = IntentIdentity(entity_id, "on", resolved_event)
        self._confirm.bind(identity)
        domain = entity_id.split(".", 1)[0]
        already_on = domain != "button" and self._entity_in_requested_state(
            hass, entity_id
        )
        if already_on and self._confirm.attempts == 0:
            self._confirm.mark_handled()
        if domain != "button":
            observed = hass.states.get(entity_id)
            if not state_is_missing(observed):
                self._confirm.observe(self._entity_in_requested_state(hass, entity_id))
        if self._confirm.override:
            self.started_by_us = False
        if self._confirm.exhausted_without_confirm(now, grace):
            self._flag_unconfirmed(entity_id)
            await self._async_mark_window(entity_id, window_end, persist=True)
            return
        if self._window_handled(entity_id):
            if self.started_for is not None and not _same_instant(
                self.started_for, window_end
            ):
                self.started_for = window_end
                if domain == "button":
                    self.button_pressed_for = window_end
                await self._async_save()
            elif self._attempted_for is not None and not _same_instant(
                self._attempted_for, window_end
            ):
                self._attempted_for = window_end
            if self._confirm.attempts == 0 or not self._confirm.should_send(now, grace):
                return
        owned = self._owns(entity_id)
        try:
            if domain == "button":
                if self._confirm.seen:
                    await self._async_mark_window(entity_id, window_end, persist=True)
                    return
                if not self._confirm.should_send(now, grace):
                    return
                await hass.services.async_call(
                    "button", "press", {"entity_id": entity_id}, blocking=True
                )
                self._confirm.record_send(now)
                self._confirm.observe(True)
                self.button_pressed_for = window_end
                self.started_by_us = True
                self._mark_started_at()
                await self._async_mark_window(entity_id, window_end, persist=True)
                return
            if domain == "climate":
                await self._async_start_climate(
                    hass, entity_id, hvac_mode, window_end, owned, now, grace
                )
                return
            if domain == "switch":
                state = hass.states.get(entity_id)
                if state is not None and state.state == STATE_ON:
                    if not owned and self._confirm.attempts == 0:
                        self.started_by_us = False
                    await self._async_mark_window(entity_id, window_end, persist=True)
                    return
                if not self._confirm.should_send(now, grace):
                    await self._async_mark_window(entity_id, window_end, persist=True)
                    return
                await hass.services.async_call(
                    "switch", "turn_on", {"entity_id": entity_id}, blocking=True
                )
                self._confirm.record_send(now)
                self.started_by_us = True
                self._mark_started_at()
                await self._async_mark_window(entity_id, window_end, persist=True)
        except HomeAssistantError:
            self._confirm.record_send(now)
            if not self._start_error_logged:
                _LOGGER.warning(
                    "Failed to start preconditioning entity %s", entity_id, exc_info=True
                )
                self._start_error_logged = True
            await self._async_mark_window(entity_id, window_end, persist=True)

    async def _async_start_climate(
        self,
        hass: HomeAssistant,
        entity_id: str,
        hvac_mode: str,
        window_end: datetime | None,
        owned: bool,
        now: datetime,
        grace: timedelta,
    ) -> None:
        state = hass.states.get(entity_id)
        if state is not None and _climate_is_active(state.state):
            if not owned and self._confirm.attempts == 0:
                self.started_by_us = False
            await self._async_mark_window(entity_id, window_end, persist=True)
            return
        if not self._confirm.should_send(now, grace):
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
            self._confirm.record_send(now)
            if not self._start_error_logged:
                _LOGGER.warning(
                    "Failed to start preconditioning entity %s", entity_id, exc_info=True
                )
                self._start_error_logged = True
            await self._async_mark_window(entity_id, window_end, persist=True)
            return
        self._confirm.record_send(now)
        self.started_by_us = True
        self._mark_started_at()
        await self._async_mark_window(entity_id, window_end, persist=True)

    def _clear_runtime_state(self) -> bool:
        changed = bool(
            self.started_by_us
            or self.started_for is not None
            or self.started_entity is not None
            or self.button_pressed_for is not None
            or self._confirm.attempts
            or self._stop_confirm.attempts
        )
        self.started_by_us = False
        self.button_pressed_for = None
        self.started_for = None
        self.started_at = None
        self.started_entity = None
        self._attempted_for = None
        self._attempted_entity = None
        self._event_key = None
        self.unconfirmed = False
        self._confirm.reset()
        self._stop_confirm.reset()
        self._start_error_logged = False
        return changed

    def _mark_started_at(self) -> None:
        if self.started_at is None:
            self.started_at = dt_util.now()

    async def _async_adopt_event(
        self,
        hass: HomeAssistant,
        entity_id: str,
        event_key: str,
        window_end: datetime | None,
        now: datetime,
    ) -> None:
        """Bind ownership and the fail-safe timer to a new calendar event."""
        self._failsafe_stopped = False
        self._failsafe_event = None
        self.started_for = None
        self._attempted_for = None
        self._attempted_entity = None
        self._confirm.reset()
        self.unconfirmed = False
        already_on = self._entity_in_requested_state(hass, entity_id)
        if self.started_by_us and already_on:
            # Climate is still running from the previous event. Keep ownership
            # and start a fresh fail-safe timer for this event.
            self.started_at = now
            self.started_for = window_end
            self.started_entity = entity_id
            self._event_key = event_key
            await self._async_save()
            return
        if not already_on:
            self.started_by_us = False
            self.started_at = None
        self._event_key = event_key
        await self._async_save()

    async def async_maintain(
        self,
        hass: HomeAssistant,
        entity_id: str | None,
        max_minutes: int,
        grace_minutes: int = DEFAULT_COMMAND_CONFIRMATION_MINUTES,
    ) -> None:
        """Leave climate running after the window. Stop only the fail-safe timeout."""
        if not self.started_by_us:
            return
        target = self.started_entity or entity_id
        if not target:
            return
        state = hass.states.get(target)
        if state_is_missing(state):
            return
        domain = target.split(".", 1)[0]
        if domain == "climate":
            still_on = _climate_is_active(state.state)
            confirmed_off = state.state == STATE_OFF
        elif domain == "switch":
            still_on = state.state == STATE_ON
            confirmed_off = state.state == STATE_OFF
        else:
            return
        self._confirm.observe(still_on)
        if self._confirm.override or confirmed_off:
            # The car timer or the user turned it off. Keep the window handled
            # so ChargePlan does not start it again.
            self.started_by_us = False
            self.started_at = None
            await self._async_save()
            return
        if self.started_at is None or not still_on:
            return
        if dt_util.now() < self.started_at + timedelta(minutes=max_minutes):
            return
        event_key = self._event_key
        await self.async_stop(hass, target, grace_minutes)
        if not self.started_by_us:
            self._failsafe_stopped = True
            self._failsafe_event = event_key
            await self._async_save()

    async def async_stop(
        self,
        hass: HomeAssistant,
        entity_id: str | None,
        grace_minutes: int = DEFAULT_COMMAND_CONFIRMATION_MINUTES,
    ) -> None:
        """Turn off a switch or climate entity only if this integration started it."""
        now = dt_util.now()
        grace = grace_period(grace_minutes)
        target = self.started_entity or entity_id
        if entity_id and self.started_entity and entity_id != self.started_entity:
            target = self.started_entity
        if not target or not self.started_by_us:
            if self._clear_runtime_state():
                await self._async_save()
            return
        domain = target.split(".", 1)[0]
        state = hass.states.get(target)
        if state_is_missing(state):
            # Unavailable is not a confirmed off. Keep ownership and retry later.
            return
        if domain == "climate":
            still_on = _climate_is_active(state.state)
            confirmed_off = state.state == STATE_OFF
        elif domain == "switch":
            still_on = state.state == STATE_ON
            confirmed_off = state.state == STATE_OFF
        else:
            still_on = False
            confirmed_off = True
        self._stop_confirm.bind(IntentIdentity(target, "off", "stop"))
        if confirmed_off and self._stop_confirm.attempts == 0:
            self._stop_confirm.mark_handled()
        self._stop_confirm.observe(confirmed_off)
        if self._confirm.override:
            self.started_by_us = False
        if self._confirm.override or confirmed_off or self._stop_confirm.seen:
            if confirmed_off or self._confirm.override:
                self._clear_runtime_state()
                await self._async_save()
                return
        if not still_on and not confirmed_off:
            return
        if self._stop_confirm.exhausted_without_confirm(now, grace):
            if not self._stop_confirm.warning_logged:
                _LOGGER.warning(
                    "Preconditioning entity %s did not confirm the stop command after retries",
                    target,
                )
                self._stop_confirm.warning_logged = True
            self.unconfirmed = True
            await self._async_save()
            return
        if not self._stop_confirm.should_send(now, grace):
            return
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
                await hass.services.async_call(
                    "switch", "turn_off", {"entity_id": target}, blocking=True
                )
            self._stop_confirm.record_send(now)
        except HomeAssistantError:
            self._stop_confirm.record_send(now)
            _LOGGER.warning(
                "Failed to stop preconditioning entity %s", target, exc_info=True
            )
        state = hass.states.get(target)
        if state_is_missing(state):
            confirmed = False
        elif domain == "climate":
            confirmed = state.state == STATE_OFF
        elif domain == "switch":
            confirmed = state.state == STATE_OFF
        else:
            confirmed = True
        if confirmed:
            self._clear_runtime_state()
        await self._async_save()
