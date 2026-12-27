"""Base entity for EV Charge Planner."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_CAR_NAME, DOMAIN
from .coordinator import EvChargePlannerCoordinator
from .helpers import merged_config


class EvChargePlannerEntity(CoordinatorEntity[EvChargePlannerCoordinator]):
    """Common device info and unique ID handling."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: EvChargePlannerCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{key}"
        self._attr_translation_key = key
        config = merged_config(coordinator.entry)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.entry.entry_id)},
            name=config.get(CONF_CAR_NAME, coordinator.entry.title),
            manufacturer="EV Charge Planner",
            model="EV Charge Planner",
        )
