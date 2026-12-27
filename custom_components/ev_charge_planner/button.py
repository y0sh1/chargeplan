"""Button platform for EV Charge Planner."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import EvChargePlannerCoordinator
from .entity import EvChargePlannerEntity

RECALCULATE = ButtonEntityDescription(
    key="recalculate_schedule",
    translation_key="recalculate_schedule",
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up planner buttons."""
    coordinator: EvChargePlannerCoordinator = hass.data[DOMAIN]["coordinators"][entry.entry_id]
    async_add_entities([RecalculateButton(coordinator)])


class RecalculateButton(EvChargePlannerEntity, ButtonEntity):
    """Force a new charging plan."""

    entity_description = RECALCULATE

    def __init__(self, coordinator: EvChargePlannerCoordinator) -> None:
        super().__init__(coordinator, RECALCULATE.key)

    async def async_press(self) -> None:
        self.coordinator.request_recalculate()
        await self.coordinator.async_request_refresh()
