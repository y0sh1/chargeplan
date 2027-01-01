"""Base entity for ChargePlan."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_CAR_NAME, DOMAIN
from .coordinator import ChargePlanCoordinator
from .helpers import merged_config


class ChargePlanEntity(CoordinatorEntity[ChargePlanCoordinator]):
    """Common device info and unique ID handling."""

    _attr_has_entity_name = True
    _config_entity = False

    def __init__(self, coordinator: ChargePlanCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{key}"
        self._attr_translation_key = key
        config = merged_config(coordinator.entry)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.entry.entry_id)},
            name=config.get(CONF_CAR_NAME, coordinator.entry.title),
            manufacturer="ChargePlan",
            model="ChargePlan",
        )

    @property
    def available(self) -> bool:
        if self._config_entity:
            return True
        snapshot = self.coordinator.snapshot
        if self._key in {"charging_mode", "failsafe_active"} and snapshot.failsafe_active:
            return True
        return bool(getattr(self.coordinator, "sources_available", True)) and super().available
