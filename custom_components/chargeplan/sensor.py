"""Sensor platform for ChargePlan."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CHARGING_MODES, CONF_PRICE_SENSOR
from .coordinator import ChargePlanCoordinator
from .entity import ChargePlanEntity
from .helpers import price_currency

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class PlannerSensorDescription(SensorEntityDescription):
    """Sensor description."""


SENSORS: tuple[PlannerSensorDescription, ...] = (
    PlannerSensorDescription(
        key="charging_mode",
        translation_key="charging_mode",
        device_class=SensorDeviceClass.ENUM,
        options=CHARGING_MODES,
    ),
    PlannerSensorDescription(
        key="next_departure",
        translation_key="next_departure",
        device_class=SensorDeviceClass.TIMESTAMP,
    ),
    PlannerSensorDescription(
        key="target_soc",
        translation_key="target_soc",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PlannerSensorDescription(
        key="planned_schedule",
        translation_key="planned_schedule",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    PlannerSensorDescription(
        key="estimated_session_cost",
        translation_key="estimated_session_cost",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    PlannerSensorDescription(
        key="available_solar_surplus",
        translation_key="available_solar_surplus",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up planner sensors."""
    coordinator: ChargePlanCoordinator = entry.runtime_data
    async_add_entities(PlannerSensor(coordinator, description) for description in SENSORS)


class PlannerSensor(ChargePlanEntity, SensorEntity):
    """A planner status sensor."""

    entity_description: PlannerSensorDescription

    def __init__(
        self,
        coordinator: ChargePlanCoordinator,
        description: PlannerSensorDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_unit_of_measurement(self) -> str | None:
        if self.entity_description.key == "estimated_session_cost":
            return price_currency(
                self.coordinator.hass, self.coordinator.config.get(CONF_PRICE_SENSOR)
            )
        return self.entity_description.native_unit_of_measurement

    @property
    def native_value(self) -> Any:
        data = self.coordinator.data or self.coordinator.snapshot
        key = self.entity_description.key
        if key == "charging_mode":
            return data.mode
        if key == "next_departure":
            return data.deadline
        if key == "target_soc":
            return data.target_soc
        if key == "planned_schedule":
            return len(data.planned_slots)
        if key == "estimated_session_cost":
            return data.estimated_cost
        if key == "available_solar_surplus":
            return data.surplus_w
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data or self.coordinator.snapshot
        if self.entity_description.key == "charging_mode":
            attrs: dict[str, Any] = {
                "warnings": data.warnings,
                "car_charge_timer_active": data.car_timer_warning,
            }
            if data.preconditioning:
                attrs["preconditioning"] = True
            if data.hold_soc is not None:
                attrs["hold_soc"] = data.hold_soc
            if data.top_off_start is not None:
                attrs["top_off_start"] = data.top_off_start.isoformat()
            if data.soc is not None:
                attrs["soc"] = data.soc
                attrs["soc_stale"] = data.soc_stale
            return attrs
        if self.entity_description.key == "planned_schedule":
            return {"slots": data.planned_slots}
        if self.entity_description.key == "next_departure":
            return {"summary": data.calendar_summary}
        return {}
