"""Button platform for ChargePlan."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import ChargePlanCoordinator
from .entity import ChargePlanEntity

PARALLEL_UPDATES = 1

RECALCULATE = ButtonEntityDescription(
    key="recalculate_schedule",
    translation_key="recalculate_schedule",
    entity_category=EntityCategory.CONFIG,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up planner buttons."""
    coordinator: ChargePlanCoordinator = entry.runtime_data
    async_add_entities([RecalculateButton(coordinator)])


class RecalculateButton(ChargePlanEntity, ButtonEntity):
    """Force a new charging plan."""

    entity_description = RECALCULATE

    def __init__(self, coordinator: ChargePlanCoordinator) -> None:
        super().__init__(coordinator, RECALCULATE.key)

    async def async_press(self) -> None:
        self.coordinator.request_recalculate()
        await self.coordinator.async_request_refresh()
