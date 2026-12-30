"""ChargePlan integration."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant

from .const import DATA_CHARGERS, DATA_COORDINATORS, DOMAIN, PLATFORMS
from .coordinator import ChargePlanCoordinator
from .upgrade_notice import async_delete_entry_issue, async_notify_delayed_top_off
from .upgrade_notice import async_migrate_entry as async_migrate_entry

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up ChargePlan from a config entry."""
    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN].setdefault(DATA_CHARGERS, {})
    hass.data[DOMAIN].setdefault(DATA_COORDINATORS, {})

    coordinator = ChargePlanCoordinator(hass, entry)
    await coordinator.async_setup()
    hass.data[DOMAIN][DATA_COORDINATORS][entry.entry_id] = coordinator
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await coordinator.async_refresh()
    async_notify_delayed_top_off(hass, entry)

    async def _async_shutdown(_event: Event) -> None:
        coordinator._shutting_down = True
        await coordinator.async_shutdown_coordinator()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_shutdown)
    )
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry and release its charger claim."""
    coordinator: ChargePlanCoordinator | None = getattr(entry, "runtime_data", None)
    if coordinator is None:
        coordinator = hass.data.get(DOMAIN, {}).get(DATA_COORDINATORS, {}).get(
            entry.entry_id
        )
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok and coordinator is not None:
        await coordinator.async_shutdown_coordinator()
        hass.data.get(DOMAIN, {}).get(DATA_COORDINATORS, {}).pop(entry.entry_id, None)
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Turn off preconditioning that ChargePlan started when the entry is removed."""
    from .helpers import merged_config
    from .preconditioning import PreconditioningController

    controller = PreconditioningController(hass, entry.entry_id)
    await controller.async_load()
    entity_id = merged_config(entry).get("precondition_entity")
    await controller.async_stop(hass, entity_id)
    async_delete_entry_issue(hass, entry)


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)
