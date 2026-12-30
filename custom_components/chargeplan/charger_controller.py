"""Charger commands and shared charger ownership registry."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store

from .const import DATA_CHARGERS, DOMAIN

_LOGGER = logging.getLogger(__name__)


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

    async def async_load(self) -> None:
        """Restore whether this entry started the charger before a restart."""
        data = await self._store.async_load() or {}
        self.started_by_us = bool(data.get("started_by_us"))

    async def _async_save(self) -> None:
        await self._store.async_save({"started_by_us": self.started_by_us})

    @property
    def charger_switch(self) -> str:
        return self.config["charger_switch"]

    def charger_is_on(self) -> bool:
        state = self.hass.states.get(self.charger_switch)
        return state is not None and state.state == STATE_ON

    async def async_apply(
        self,
        *,
        should_charge: bool,
        current_a: float | None,
        phases: int | None,
        stop_manual: bool,
        allow_commands: bool,
    ) -> None:
        """Apply the desired charger state when this entry is allowed to command it."""
        if not allow_commands:
            return
        if should_charge:
            if phases is not None:
                await self._async_set_phases(phases)
            if current_a is not None:
                await self._async_set_current(current_a)
            if not self.charger_is_on():
                await self._async_call("switch", "turn_on", self.charger_switch)
                self.started_by_us = True
                await self._async_save()
            elif not self.started_by_us:
                # Charger was already on; treat continued control as ours only if we started it.
                pass
            else:
                self.started_by_us = True
            return

        if self.charger_is_on() and (self.started_by_us or stop_manual):
            await self._async_call("switch", "turn_off", self.charger_switch)
            self.started_by_us = False
            await self._async_save()

    async def async_release(self, *, stop_if_started: bool) -> None:
        """Release ownership. Optionally stop charging that this entry started."""
        if stop_if_started and self.started_by_us and self.charger_is_on():
            await self._async_call("switch", "turn_off", self.charger_switch)
        self.started_by_us = False
        await self._async_save()
        release_charger(self.hass, self.charger_switch, self.entry_id)

    async def _async_set_current(self, current_a: float) -> None:
        entity_id = self.config.get("charger_current_entity")
        if not entity_id:
            return
        state = self.hass.states.get(entity_id)
        minimum = float(state.attributes.get("min", 6)) if state else 6
        maximum = float(state.attributes.get("max", 16)) if state else 16
        value = max(minimum, min(maximum, float(current_a)))
        if state is not None:
            try:
                if abs(float(state.state) - value) < 0.01:
                    return
            except (TypeError, ValueError):
                pass
        await self._async_call(
            "number", "set_value", entity_id, extra={"value": value}
        )

    async def _async_set_phases(self, phases: int) -> None:
        entity_id = self.config.get("phase_mode_entity")
        if not entity_id:
            return
        value = (
            self.config.get("phase_1_value")
            if phases <= 1
            else self.config.get("phase_3_value")
        )
        if value is None:
            return
        domain = entity_id.split(".", 1)[0]
        state = self.hass.states.get(entity_id)
        if domain == "select":
            if state is not None and state.state == str(value):
                return
            await self._async_call(
                "select", "select_option", entity_id, extra={"option": str(value)}
            )
        elif domain == "number":
            if state is not None:
                try:
                    if abs(float(state.state) - float(value)) < 0.01:
                        return
                except (TypeError, ValueError):
                    pass
            await self._async_call(
                "number", "set_value", entity_id, extra={"value": float(value)}
            )
        elif domain == "switch":
            want_on = phases > 1
            if state is not None and (state.state == STATE_ON) == want_on:
                return
            service = "turn_on" if want_on else "turn_off"
            await self._async_call("switch", service, entity_id)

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
        except HomeAssistantError:
            _LOGGER.warning(
                "Failed to call %s.%s for %s", domain, service, entity_id, exc_info=True
            )
