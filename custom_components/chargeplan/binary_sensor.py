"""Binary sensor platform for ChargePlan."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import ChargePlanCoordinator
from .entity import ChargePlanEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class PlannerBinarySensorDescription(BinarySensorEntityDescription):
    """Binary sensor description."""


BINARY_SENSORS: tuple[PlannerBinarySensorDescription, ...] = (
    PlannerBinarySensorDescription(
        key="charge_limit_warning",
        translation_key="charge_limit_warning",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    PlannerBinarySensorDescription(
        key="car_home_and_plugged_in",
        translation_key="car_home_and_plugged_in",
    ),
    PlannerBinarySensorDescription(
        key="failsafe_active",
        translation_key="failsafe_active",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up planner binary sensors."""
    coordinator: ChargePlanCoordinator = entry.runtime_data
    async_add_entities(
        PlannerBinarySensor(coordinator, description) for description in BINARY_SENSORS
    )


class PlannerBinarySensor(ChargePlanEntity, BinarySensorEntity):
    """A planner binary sensor."""

    entity_description: PlannerBinarySensorDescription

    def __init__(
        self,
        coordinator: ChargePlanCoordinator,
        description: PlannerBinarySensorDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool:
        data = self.coordinator.data or self.coordinator.snapshot
        key = self.entity_description.key
        if key == "charge_limit_warning":
            return data.charge_limit_warning
        if key == "car_home_and_plugged_in":
            return data.home_and_plugged
        if key == "failsafe_active":
            return data.failsafe_active
        return False

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data or self.coordinator.snapshot
        if self.entity_description.key == "charge_limit_warning":
            return {"reason": data.charge_limit_reason}
        if self.entity_description.key == "failsafe_active":
            return {"reason": data.failsafe_reason}
        return {}
