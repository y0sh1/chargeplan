"""Repair flows for ChargePlan."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import entity_registry as er

from .const import (
    CONF_LAST_NOTIFIED_FEATURE,
    CONF_TOP_OFF_HOLD_SOC,
    DEFAULT_TOP_OFF_HOLD_SOC,
    DOMAIN,
    FEATURE_DELAYED_TOP_OFF,
)

_LOGGER = logging.getLogger(__name__)


class DelayedTopOffRepairFlow(RepairsFlow):
    """Let the user enable delayed top-off or dismiss the upgrade notice."""

    def __init__(self, entry_id: str | None) -> None:
        self._entry_id = entry_id

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        entry = (
            self.hass.config_entries.async_get_entry(self._entry_id)
            if self._entry_id
            else None
        )
        current = {**(entry.data if entry else {}), **(entry.options if entry else {})}
        if user_input is not None and entry is not None:
            options = {**entry.data, **entry.options, **user_input}
            options.pop("enable_delayed_top_off", None)
            options[CONF_LAST_NOTIFIED_FEATURE] = FEATURE_DELAYED_TOP_OFF
            if user_input.get("enable_delayed_top_off"):
                registry = er.async_get(self.hass)
                entity_id = registry.async_get_entity_id(
                    "switch", DOMAIN, f"{entry.entry_id}_delayed_top_off_enabled"
                )
                if entity_id:
                    try:
                        await self.hass.services.async_call(
                            "switch", "turn_on", {"entity_id": entity_id}, blocking=True
                        )
                    except Exception:  # noqa: BLE001
                        _LOGGER.warning(
                            "Failed to enable delayed top-off switch %s",
                            entity_id,
                            exc_info=True,
                        )
            self.hass.config_entries.async_update_entry(entry, options=options)
            return self.async_create_entry(data={})

        hold = current.get(CONF_TOP_OFF_HOLD_SOC, DEFAULT_TOP_OFF_HOLD_SOC)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        "enable_delayed_top_off",
                        description={"suggested_value": False},
                    ): bool,
                    vol.Required(
                        CONF_TOP_OFF_HOLD_SOC,
                        description={"suggested_value": hold},
                    ): vol.All(vol.Coerce(float), vol.Range(min=1, max=100)),
                }
            ),
        )


async def async_create_fix_flow(
    hass: HomeAssistant,
    issue_id: str,
    data: dict[str, str | int | float | None] | None,
) -> RepairsFlow:
    """Create the fix flow for a ChargePlan repair issue."""
    entry_id = None if data is None else data.get("entry_id")
    return DelayedTopOffRepairFlow(str(entry_id) if entry_id else None)
