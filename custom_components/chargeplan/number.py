"""Number platform for ChargePlan."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import NumberEntity, NumberEntityDescription, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    EntityCategory,
    UnitOfElectricCurrent,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity

from .const import (
    CONF_BOOST_TARGET_SOC,
    CONF_FALLBACK_MIN_SOC,
    DEFAULT_FALLBACK_MIN_SOC,
    DEFAULT_MAX_CURRENT,
)
from .coordinator import ChargePlanCoordinator
from .entity import ChargePlanEntity
from .helpers import merged_config


@dataclass(frozen=True, kw_only=True)
class PlannerNumberDescription(NumberEntityDescription):
    """Number description with the runtime settings attribute name."""

    setting: str


NUMBERS: tuple[PlannerNumberDescription, ...] = (
    PlannerNumberDescription(
        key="fallback_min_soc",
        translation_key="fallback_min_soc",
        setting="fallback_min_soc",
        native_min_value=1,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
    ),
    PlannerNumberDescription(
        key="max_charging_current",
        translation_key="max_charging_current",
        setting="max_current",
        native_min_value=6,
        native_max_value=32,
        native_step=1,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
    ),
    PlannerNumberDescription(
        key="boost_target_soc",
        translation_key="boost_target_soc",
        setting="boost_target_soc",
        native_min_value=1,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
    ),
)

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up planner numbers."""
    coordinator: ChargePlanCoordinator = entry.runtime_data
    async_add_entities(PlannerNumber(coordinator, description) for description in NUMBERS)


class NumberRestoreData(ExtraStoredData):
    """Persisted number value used when the last state is unavailable."""

    def __init__(self, value: float | None) -> None:
        self.value = value

    def as_dict(self) -> dict[str, float | None]:
        return {"value": self.value}


class PlannerNumber(ChargePlanEntity, NumberEntity, RestoreEntity):
    """A planner configuration number."""

    entity_description: PlannerNumberDescription

    def __init__(
        self,
        coordinator: ChargePlanCoordinator,
        description: PlannerNumberDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._config_entity = True
        config = merged_config(coordinator.entry)
        if description.setting == "fallback_min_soc":
            coordinator.settings.fallback_min_soc = float(
                config.get(CONF_FALLBACK_MIN_SOC, DEFAULT_FALLBACK_MIN_SOC)
            )
        elif description.setting == "max_current":
            coordinator.settings.max_current = float(DEFAULT_MAX_CURRENT)
        elif description.setting == "boost_target_soc":
            boost = config.get(CONF_BOOST_TARGET_SOC)
            coordinator.settings.boost_target_soc = (
                float(boost) if boost not in (None, "") else None
            )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        extra = await self.async_get_last_extra_data()
        last_state = await self.async_get_last_state()
        value = None
        if extra is not None and extra.as_dict().get("value") is not None:
            value = extra.as_dict().get("value")
        elif last_state is not None and last_state.state not in {
            STATE_UNAVAILABLE,
            STATE_UNKNOWN,
        }:
            value = last_state.state
        if value is None:
            return
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return
        # Options win over a restored number for fallback SoC and boost target.
        if self.entity_description.setting in {"fallback_min_soc", "boost_target_soc"}:
            config = merged_config(self.coordinator.entry)
            if self.entity_description.setting in config:
                return
        setattr(self.coordinator.settings, self.entity_description.setting, parsed)

    @property
    def native_value(self) -> float | None:
        value = getattr(self.coordinator.settings, self.entity_description.setting)
        if value is None:
            return None
        return float(value)

    @property
    def extra_restore_state_data(self) -> ExtraStoredData:
        return NumberRestoreData(self.native_value)

    async def async_set_native_value(self, value: float) -> None:
        setattr(self.coordinator.settings, self.entity_description.setting, float(value))
        self.coordinator.request_recalculate()
        await self.coordinator.async_request_refresh()
        self.async_write_ha_state()
