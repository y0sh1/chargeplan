"""One-time upgrade notice for newly available ChargePlan features."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .const import (
    CONF_LAST_NOTIFIED_FEATURE,
    DOMAIN,
    FEATURE_DELAYED_TOP_OFF,
    ISSUE_DELAYED_TOP_OFF,
)


def issue_id_for_entry(entry_id: str) -> str:
    """Return the repair issue id for one config entry."""
    return f"{ISSUE_DELAYED_TOP_OFF}_{entry_id}"


def feature_already_notified(entry: ConfigEntry) -> bool:
    """Return True when this entry has already been told about delayed top-off."""
    marker = entry.options.get(CONF_LAST_NOTIFIED_FEATURE) or entry.data.get(
        CONF_LAST_NOTIFIED_FEATURE
    )
    return marker == FEATURE_DELAYED_TOP_OFF


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Bump the config entry minor version for the delayed top-off upgrade."""
    if entry.version == 1 and entry.minor_version < 2:
        hass.config_entries.async_update_entry(entry, minor_version=2)
    return True


def async_notify_delayed_top_off(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Create a one-time repair issue for upgraded entries."""
    if feature_already_notified(entry):
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id_for_entry(entry.entry_id),
        is_fixable=True,
        is_persistent=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_DELAYED_TOP_OFF,
        translation_placeholders={"name": entry.title},
        data={"entry_id": entry.entry_id},
    )
    data = {**entry.data, CONF_LAST_NOTIFIED_FEATURE: FEATURE_DELAYED_TOP_OFF}
    hass.config_entries.async_update_entry(entry, data=data)
