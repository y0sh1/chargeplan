"""ChargePlan integration."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DATA_CHARGERS, DOMAIN, PLATFORMS
from .coordinator import ChargePlanCoordinator
from .upgrade_notice import async_delete_entry_issue, async_notify_delayed_top_off
from .upgrade_notice import async_migrate_entry as async_migrate_entry

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up ChargePlan from a config entry."""
    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN].setdefault(DATA_CHARGERS, {})

    coordinator = ChargePlanCoordinator(hass, entry)
    await coordinator.async_setup()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await coordinator.async_start_listening()
    await coordinator.async_refresh()
    async_notify_delayed_top_off(hass, entry)

    async def _async_shutdown(_event: Event) -> None:
        coordinator._shutting_down = True
        await coordinator.async_shutdown_coordinator()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_shutdown)
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry and release its charger claim."""
    coordinator: ChargePlanCoordinator | None = getattr(entry, "runtime_data", None)
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok and coordinator is not None:
        await coordinator.async_shutdown_coordinator()
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Turn off preconditioning that ChargePlan started when the entry is removed."""
    from .charger_controller import ChargerController
    from .const import DOMAIN
    from .helpers import merged_config
    from .preconditioning import PreconditioningController

    config = merged_config(entry)
    controller = PreconditioningController(hass, entry.entry_id)
    await controller.async_load()
    entity_id = config.get("precondition_entity")
    await controller.async_stop(hass, entity_id)
    charger = ChargerController(hass, config, entry.entry_id)
    await charger.async_load()
    if charger.started_by_us and charger.observe_charger_on():
        await charger.async_release(stop_if_started=True, restore=True)
    else:
        await charger.async_restore_originals()
    await charger.async_remove_store()
    await controller.async_remove_store()
    limit_store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.limit")
    await limit_store.async_remove()
    async_delete_entry_issue(hass, entry)
