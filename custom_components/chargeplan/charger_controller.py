"""Charger commands and shared charger ownership registry."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .command_confirm import MAX_COMMAND_SENDS, ConfirmTracker, IntentIdentity, grace_period
from .const import DATA_CHARGERS, DEFAULT_COMMAND_CONFIRMATION_MINUTES, DOMAIN
from .helpers import state_is_missing

_LOGGER = logging.getLogger(__name__)


def _optional_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _entity_float(hass: HomeAssistant, entity_id: str) -> float | None:
    state = hass.states.get(entity_id)
    if state_is_missing(state):
        return None
    try:
        return float(state.state)
    except (TypeError, ValueError):
        return None


def _entity_text(hass: HomeAssistant, entity_id: str) -> str | None:
    state = hass.states.get(entity_id)
    if state_is_missing(state):
        return None
    return str(state.state)


@dataclass
class ChargerClaim:
    """Ownership state for one charger switch."""

    claims: set[str] = field(default_factory=set)
    owner: str | None = None
    conflict: bool = False


def _registry(hass: HomeAssistant) -> dict[str, ChargerClaim]:
    """Return the charger registry stored in hass.data."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    return domain_data.setdefault(DATA_CHARGERS, {})


def get_claim(hass: HomeAssistant, charger_entity: str) -> ChargerClaim:
    """Return the claim record for a charger, creating it when needed."""
    registry = _registry(hass)
    if charger_entity not in registry:
        registry[charger_entity] = ChargerClaim()
    return registry[charger_entity]


def claim_charger(hass: HomeAssistant, charger_entity: str, entry_id: str) -> ChargerClaim:
    """Claim a charger for an entry and detect conflicts."""
    claim = get_claim(hass, charger_entity)
    claim.claims.add(entry_id)
    if len(claim.claims) > 1:
        if not claim.conflict:
            _LOGGER.warning(
                "Charger conflict on %s: entries %s",
                charger_entity,
                ", ".join(sorted(claim.claims)),
            )
        claim.conflict = True
        claim.owner = None
    else:
        claim.conflict = False
        claim.owner = entry_id
    return claim


def release_charger(hass: HomeAssistant, charger_entity: str, entry_id: str) -> ChargerClaim:
    """Release a charger claim and clear a conflict when only one claim remains."""
    claim = get_claim(hass, charger_entity)
    claim.claims.discard(entry_id)
    if len(claim.claims) > 1:
        claim.conflict = True
        claim.owner = None
    elif len(claim.claims) == 1:
        claim.conflict = False
        claim.owner = next(iter(claim.claims))
    else:
        claim.conflict = False
        claim.owner = None
    return claim


def owns_charger(hass: HomeAssistant, charger_entity: str, entry_id: str) -> bool:
    """Return True when this entry is the sole owner of the charger."""
    claim = get_claim(hass, charger_entity)
    return claim.owner == entry_id and not claim.conflict


def has_conflict(hass: HomeAssistant, charger_entity: str) -> bool:
    """Return True when more than one entry currently claims the charger."""
    return get_claim(hass, charger_entity).conflict


class ChargerController:
    """Send charger commands and remember whether this entry started charging."""

    def __init__(self, hass: HomeAssistant, config: dict[str, Any], entry_id: str) -> None:
        self.hass = hass
        self.config = config
        self.entry_id = entry_id
        self.started_by_us = False
        self._store: Store[dict[str, Any]] = Store(
            hass, 1, f"{DOMAIN}.{entry_id}.charger"
        )
        self._saved: dict[str, Any] | None = None
        self._pending_switch: str | None = None
        self._seen_charger_on = False
        self._user_stopped_charging = False
        self._last_current: float | None = None
        self._last_phase_value: str | None = None
        self._warned_calls: set[Any] = set()
        self._on_confirm = ConfirmTracker()
        self._off_confirm = ConfirmTracker()
        self._current_confirm = ConfirmTracker()
        self._phase_confirm = ConfirmTracker()
        self._last_charger_on: bool | None = None
        self.unconfirmed = False
        self._original_current: float | None = None
        self._commanded_current: float | None = None
        self._original_phase: str | None = None
        self._commanded_phase: str | None = None
        self._current_entity: str | None = None
        self._phase_entity: str | None = None
        self._switch_entity: str | None = None

    def _grace(self) -> timedelta:
        return grace_period(
            self.config.get(
                "command_confirmation_minutes", DEFAULT_COMMAND_CONFIRMATION_MINUTES
            )
        )

    def _snapshot(self) -> dict[str, Any]:
        return {
            "started_by_us": self.started_by_us,
            "on_confirm": self._on_confirm.as_dict(),
            "off_confirm": self._off_confirm.as_dict(),
            "original_current": self._original_current,
            "commanded_current": self._commanded_current,
            "original_phase": self._original_phase,
            "commanded_phase": self._commanded_phase,
            "current_confirm": self._current_confirm.as_dict(),
            "phase_confirm": self._phase_confirm.as_dict(),
            "last_charger_on": self._last_charger_on,
            "last_current": self._last_current,
            "last_phase_value": self._last_phase_value,
            "charger_switch": self._switch_entity or self.config.get("charger_switch"),
            "current_entity": self._current_entity
            or self.config.get("charger_current_entity"),
            "phase_entity": self._phase_entity or self.config.get("phase_mode_entity"),
        }

    async def async_load(self) -> None:
        """Restore whether this entry started the charger before a restart."""
        data = await self._store.async_load() or {}
        self.started_by_us = bool(data.get("started_by_us"))
        if isinstance(data.get("on_confirm"), dict):
            self._on_confirm.load_dict(data.get("on_confirm"))
        if isinstance(data.get("off_confirm"), dict):
            self._off_confirm.load_dict(data.get("off_confirm"))
        if isinstance(data.get("current_confirm"), dict):
            self._current_confirm.load_dict(data.get("current_confirm"))
        if isinstance(data.get("phase_confirm"), dict):
            self._phase_confirm.load_dict(data.get("phase_confirm"))
        self._seen_charger_on = self._on_confirm.seen
        self._user_stopped_charging = self._on_confirm.override
        last_on = data.get("last_charger_on")
        self._last_charger_on = bool(last_on) if last_on is not None else None
        self._last_current = _optional_float(data.get("last_current"))
        phase_value = data.get("last_phase_value")
        self._last_phase_value = str(phase_value) if phase_value is not None else None
        self._switch_entity = data.get("charger_switch") or self.config.get("charger_switch")
        self._current_entity = data.get("current_entity") or self.config.get(
            "charger_current_entity"
        )
        self._phase_entity = data.get("phase_entity") or self.config.get("phase_mode_entity")
        current_entity = self.config.get("charger_current_entity")
        phase_entity = self.config.get("phase_mode_entity")
        self._original_current = _optional_float(data.get("original_current"))
        self._commanded_current = _optional_float(data.get("commanded_current"))
        self._pending_current_restore = bool(
            self._current_entity
            and current_entity
            and self._current_entity != current_entity
        )
        if self._pending_current_restore:
            self._current_confirm.reset()
            self._last_current = None
        if self._phase_entity and phase_entity and self._phase_entity != phase_entity:
            self._original_phase = None
            self._commanded_phase = None
            self._phase_confirm.reset()
            self._last_phase_value = None
        else:
            phase = data.get("original_phase")
            self._original_phase = str(phase) if phase is not None else None
            commanded_phase = data.get("commanded_phase")
            self._commanded_phase = (
                str(commanded_phase) if commanded_phase is not None else None
            )
        if (
            self._switch_entity
            and self.config.get("charger_switch")
            and self._switch_entity != self.config.get("charger_switch")
        ):
            self.started_by_us = bool(data.get("started_by_us"))
        self._saved = self._snapshot()

    async def async_adopt_configured_entities(self) -> None:
        """Stop and restore the previous charger when the configured entity changed."""
        configured = self.config.get("charger_switch")
        previous = self._switch_entity
        if previous and configured and previous != configured:
            state = self.hass.states.get(previous)
            if self.started_by_us and state is not None and state.state == STATE_ON:
                await self._async_call("switch", "turn_off", previous)
            await self.async_restore_originals()
            release_charger(self.hass, previous, self.entry_id)
            self.started_by_us = False
            self._on_confirm.reset()
            self._off_confirm.reset()
            self._last_charger_on = None
        self._switch_entity = configured
        if getattr(self, "_pending_current_restore", False):
            await self._async_restore_current()
            self._original_current = None
            self._commanded_current = None
            self._pending_current_restore = False
        self._current_entity = self.config.get("charger_current_entity")
        self._phase_entity = self.config.get("phase_mode_entity")
        await self._async_save()

    async def async_reset_intent(self) -> None:
        """Start a new charger intent after plug-in, arrival, or a desired-state change."""
        self._on_confirm.reset()
        self._off_confirm.reset()
        self._current_confirm.reset()
        self._phase_confirm.reset()
        self._pending_switch = None
        self._seen_charger_on = False
        self._user_stopped_charging = False
        self._last_current = None
        self._last_phase_value = None
        self._last_charger_on = None
        self.unconfirmed = False
        await self._async_save()

    async def _async_save(self, *, immediate: bool = False) -> None:
        data = self._snapshot()
        if data == self._saved:
            return
        ownership_changed = self._saved is None or any(
            data.get(key) != self._saved.get(key)
            for key in ("started_by_us", "on_confirm", "off_confirm")
        )
        if immediate or ownership_changed:
            await self._store.async_save(data)
        else:
            self._store.async_delay_save(self._snapshot, 180)
        self._saved = data

    @property
    def charger_switch(self) -> str:
        return self.config["charger_switch"]

    def charger_is_on(self) -> bool:
        observed = self.observe_charger_on()
        if observed is None:
            return bool(self._last_charger_on)
        return observed

    def observe_charger_on(self) -> bool | None:
        state = self.hass.states.get(self.charger_switch)
        if state_is_missing(state):
            return None
        return state.state == STATE_ON

    async def async_apply(
        self,
        *,
        should_charge: bool,
        current_a: float | None,
        phases: int | None,
        stop_manual: bool,
        allow_commands: bool,
        intent_reason: str = "charge",
    ) -> None:
        """Apply the desired charger state when this entry is allowed to command it."""
        if not allow_commands:
            return
        now = dt_util.now()
        grace = self._grace()
        observed_on = self.observe_charger_on()
        if observed_on is None:
            return
        if should_charge:
            self._off_confirm.reset()
            on_identity = IntentIdentity(self.charger_switch, "on", intent_reason)
            self._on_confirm.bind(on_identity)
            if phases is not None:
                await self._async_set_phases(phases, now, grace)
            if current_a is not None:
                await self._async_set_current(current_a, now, grace)
            if observed_on and self._on_confirm.attempts == 0:
                self._on_confirm.mark_handled()
            self._on_confirm.observe(observed_on)
            self._last_charger_on = observed_on
            self._seen_charger_on = self._on_confirm.seen
            self._user_stopped_charging = self._on_confirm.override
            if self._user_stopped_charging:
                self.started_by_us = False
                await self._async_save()
                return
            if observed_on:
                self._pending_switch = None
                await self._async_save()
                return
            if self._on_confirm.exhausted_without_confirm(now, grace):
                self._flag_unconfirmed("charger switch on")
                await self._async_save()
                return
            if not self._on_confirm.should_send(now, grace):
                return
            await self._async_call("switch", "turn_on", self.charger_switch)
            self._on_confirm.record_send(now)
            self._pending_switch = "on"
            self.started_by_us = True
            await self._async_save()
            return

        self._on_confirm.reset()
        self._user_stopped_charging = False
        self._seen_charger_on = False
        self._last_current = None
        self._last_phase_value = None
        self._current_confirm.reset()
        self._phase_confirm.reset()
        off_reason = "stop_manual" if stop_manual else "stop"
        self._off_confirm.bind(IntentIdentity(self.charger_switch, "off", off_reason))
        charger_on = observed_on
        # A rise while ChargePlan wants the charger off is a new unwanted start,
        # not a manual override of the previous off intent. With
        # stop_manual_charging on, that includes Zaptec/Easee auto-start.
        # After a restart last_charger_on may be missing; a confirmed off plus
        # the charger now on is the same new unwanted start.
        rose = charger_on and (
            self._last_charger_on is False
            or (self._last_charger_on is None and self._off_confirm.seen)
        )
        if rose and (self.started_by_us or stop_manual):
            self._off_confirm.reset()
            self._off_confirm.bind(
                IntentIdentity(self.charger_switch, "off", off_reason)
            )
            self.unconfirmed = False
        self._last_charger_on = charger_on
        if stop_manual:
            # Stopping unwanted charging is the documented meaning of the option.
            # Do not treat a later auto-start as a user override of turn_off.
            if self._off_confirm.attempts > 0 and not charger_on:
                self._off_confirm.seen = True
                self._off_confirm.override = False
        else:
            self._off_confirm.observe(not charger_on)
            if self._off_confirm.override:
                self.started_by_us = False
        if not charger_on:
            self._pending_switch = None
            if self.started_by_us:
                self.started_by_us = False
            await self._async_save()
            return
        if not (self.started_by_us or stop_manual):
            return
        if self._off_confirm.exhausted_without_confirm(now, grace):
            self._flag_unconfirmed("charger switch off")
            await self._async_save()
            return
        if not self._off_confirm.should_send(now, grace):
            return
        await self._async_call("switch", "turn_off", self.charger_switch)
        self._off_confirm.record_send(now)
        self._pending_switch = "off"
        await self._async_save()

    async def async_release_and_wait(self, *, stop_if_started: bool, restore: bool = False) -> None:
        """Finish a bounded stop before the entry is removed."""
        grace = self._grace()
        for attempt in range(3):
            await self.async_release(stop_if_started=stop_if_started, restore=False)
            if not stop_if_started or self.observe_charger_on() is False:
                break
            if self._off_confirm.gave_up:
                break
            if attempt < 2:
                await asyncio.sleep(grace.total_seconds())
        if restore:
            await self.async_restore_originals()
        release_charger(self.hass, self.charger_switch, self.entry_id)

    async def async_release(self, *, stop_if_started: bool, restore: bool = False) -> None:
        """Release ownership. Optionally stop charging that this entry started."""
        observed = self.observe_charger_on()
        if stop_if_started and self.started_by_us and observed is not False:
            now = dt_util.now()
            grace = self._grace()
            self._off_confirm.bind(
                IntentIdentity(self.charger_switch, "off", "release")
            )
            if observed:
                self._off_confirm.observe(False)
                if self._off_confirm.exhausted_without_confirm(now, grace):
                    self._flag_unconfirmed("charger switch off")
                elif self._off_confirm.should_send(now, grace):
                    await self._async_call("switch", "turn_off", self.charger_switch)
                    self._off_confirm.record_send(now)
                if (
                    self.observe_charger_on() is not False
                    and not self._off_confirm.gave_up
                    and self._off_confirm.attempts < MAX_COMMAND_SENDS
                ):
                    if restore:
                        await self.async_restore_originals()
                    await self._async_save(immediate=True)
                    return
        if restore:
            await self.async_restore_originals()
        self.started_by_us = False
        self._pending_switch = None
        self._seen_charger_on = False
        self._user_stopped_charging = False
        self._last_current = None
        self._last_phase_value = None
        self._on_confirm.reset()
        self._off_confirm.reset()
        self._current_confirm.reset()
        self._phase_confirm.reset()
        self._last_charger_on = None
        self.unconfirmed = False
        await self._async_save()
        release_charger(self.hass, self.charger_switch, self.entry_id)

    async def async_restore_originals(self) -> None:
        """Restore charger current and phase when this entry still owns the last command."""
        claim = get_claim(self.hass, self.charger_switch)
        if claim.claims - {self.entry_id}:
            # Another entry claimed the charger. Drop stale originals so a later
            # release cannot overwrite a newer user value.
            self._original_current = None
            self._commanded_current = None
            self._original_phase = None
            self._commanded_phase = None
            await self._async_save()
            return
        current_done = await self._async_restore_current()
        phase_done = await self._async_restore_phase()
        if current_done:
            self._original_current = None
            self._commanded_current = None
        if phase_done:
            self._original_phase = None
            self._commanded_phase = None
        await self._async_save()

    async def async_remove_store(self) -> None:
        """Delete this entry's charger store."""
        await self._store.async_remove()

    async def _async_restore_current(self) -> bool:
        entity_id = self._current_entity or self.config.get("charger_current_entity")
        if (
            not entity_id
            or self._original_current is None
            or self._commanded_current is None
        ):
            return True
        current = _entity_float(self.hass, entity_id)
        if current is None:
            return False
        if abs(current - self._commanded_current) >= 0.01:
            return True
        if abs(current - self._original_current) < 0.01:
            return True
        await self._async_call(
            "number",
            "set_value",
            entity_id,
            extra={"value": self._original_current},
        )
        return True

    async def _async_restore_phase(self) -> bool:
        entity_id = self._phase_entity or self.config.get("phase_mode_entity")
        if not entity_id or self._original_phase is None or self._commanded_phase is None:
            return True
        current = _entity_text(self.hass, entity_id)
        if current is None:
            return False
        if current != self._commanded_phase:
            return True
        if current == self._original_phase:
            return True
        domain = entity_id.split(".", 1)[0]
        if domain == "select":
            await self._async_call(
                "select",
                "select_option",
                entity_id,
                extra={"option": self._original_phase},
            )
        elif domain == "number":
            try:
                value = float(self._original_phase)
            except (TypeError, ValueError):
                return False
            await self._async_call(
                "number", "set_value", entity_id, extra={"value": value}
            )
        elif domain == "switch":
            service = "turn_on" if self._original_phase == STATE_ON else "turn_off"
            await self._async_call("switch", service, entity_id)
        return True

    def _flag_unconfirmed(self, label: str) -> None:
        self.unconfirmed = True
        if label not in self._warned_calls:
            _LOGGER.warning(
                "ChargePlan command was not confirmed after retries: %s", label
            )
            self._warned_calls.add(label)

    async def _async_set_current(
        self, current_a: float, now=None, grace=None
    ) -> None:
        entity_id = self.config.get("charger_current_entity")
        if not entity_id:
            return
        self._current_entity = entity_id
        state = self.hass.states.get(entity_id)
        if state_is_missing(state):
            return
        minimum = float(state.attributes.get("min", 6)) if state else 6
        maximum = float(state.attributes.get("max", 16)) if state else 16
        value = max(minimum, min(maximum, float(current_a)))
        now = now or dt_util.now()
        grace = grace or self._grace()
        if self._original_current is None:
            known = _entity_float(self.hass, entity_id)
            if known is not None and abs(known - value) >= 0.01:
                self._original_current = known
        if self._last_current is None or abs(self._last_current - value) >= 0.01:
            self._current_confirm.bind(
                IntentIdentity(entity_id, f"{value:.2f}", "current")
            )
            self._last_current = value
            self._commanded_current = value
        matched = False
        if state is not None:
            try:
                matched = abs(float(state.state) - value) < 0.01
            except (TypeError, ValueError):
                matched = False
        self._current_confirm.observe(matched)
        if matched or self._current_confirm.override:
            return
        if self._current_confirm.exhausted_without_confirm(now, grace):
            self._flag_unconfirmed(f"charger current {entity_id}")
            return
        if not self._current_confirm.should_send(now, grace):
            return
        await self._async_call(
            "number", "set_value", entity_id, extra={"value": value}
        )
        self._current_confirm.record_send(now)

    async def _async_set_phases(self, phases: int, now=None, grace=None) -> None:
        entity_id = self.config.get("phase_mode_entity")
        if not entity_id:
            return
        domain = entity_id.split(".", 1)[0]
        if domain not in {"select", "number", "switch"}:
            return
        self._phase_entity = entity_id
        value = (
            self.config.get("phase_1_value")
            if phases <= 1
            else self.config.get("phase_3_value")
        )
        if value in (None, ""):
            value = "1" if phases <= 1 else "3"
        commanded = str(value)
        now = now or dt_util.now()
        grace = grace or self._grace()
        restore_value = (
            STATE_ON if phases > 1 else "off" if domain == "switch" else commanded
        )
        if self._original_phase is None:
            known = _entity_text(self.hass, entity_id)
            if known is not None and known != restore_value:
                self._original_phase = known
        if self._last_phase_value != commanded:
            self._phase_confirm.bind(IntentIdentity(entity_id, commanded, "phase"))
            self._last_phase_value = commanded
            self._commanded_phase = restore_value
        state = self.hass.states.get(entity_id)
        matched = False
        if domain == "select":
            matched = state is not None and state.state == str(value)
        elif domain == "number" and state is not None:
            try:
                matched = abs(float(state.state) - float(value)) < 0.01
            except (TypeError, ValueError):
                matched = False
        elif domain == "switch":
            want_on = phases > 1
            matched = state is not None and (state.state == STATE_ON) == want_on
        self._phase_confirm.observe(matched)
        if matched or self._phase_confirm.override:
            return
        if self._phase_confirm.exhausted_without_confirm(now, grace):
            self._flag_unconfirmed(f"charger phase {entity_id}")
            return
        if not self._phase_confirm.should_send(now, grace):
            return
        if domain == "select":
            await self._async_call(
                "select", "select_option", entity_id, extra={"option": str(value)}
            )
        elif domain == "number":
            await self._async_call(
                "number", "set_value", entity_id, extra={"value": float(value)}
            )
        elif domain == "switch":
            service = "turn_on" if phases > 1 else "turn_off"
            await self._async_call("switch", service, entity_id)
        self._phase_confirm.record_send(now)

    async def _async_call(
        self,
        domain: str,
        service: str,
        entity_id: str,
        extra: dict[str, Any] | None = None,
    ) -> None:
        """Call a Home Assistant service and log failures without crashing."""
        data = {"entity_id": entity_id}
        if extra:
            data.update(extra)
        try:
            await self.hass.services.async_call(domain, service, data, blocking=True)
            self._warned_calls.discard((domain, service, entity_id))
        except HomeAssistantError:
            warning_key = (domain, service, entity_id)
            if warning_key not in self._warned_calls:
                _LOGGER.warning(
                    "Failed to call %s.%s for %s",
                    domain,
                    service,
                    entity_id,
                    exc_info=True,
                )
                self._warned_calls.add(warning_key)
