"""Switch platform for ChargePlan."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity

from .coordinator import ChargePlanCoordinator
from .entity import ChargePlanEntity

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class PlannerSwitchDescription(SwitchEntityDescription):
    """Switch description with the runtime settings attribute name."""

    setting: str
    restore: bool = True
    default: bool = False


SWITCHES: tuple[PlannerSwitchDescription, ...] = (
    PlannerSwitchDescription(
        key="planner_enabled",
        translation_key="planner_enabled",
        setting="planner_enabled",
        default=True,
        entity_category=EntityCategory.CONFIG,
    ),
    PlannerSwitchDescription(
        key="solar_surplus_enabled",
        translation_key="solar_surplus_enabled",
        setting="solar_enabled",
        default=False,
        entity_category=EntityCategory.CONFIG,
    ),
    PlannerSwitchDescription(
        key="negative_price_enabled",
        translation_key="negative_price_enabled",
        setting="negative_price_enabled",
        default=False,
        entity_category=EntityCategory.CONFIG,
    ),
    PlannerSwitchDescription(
        key="auto_raise_charge_limit",
        translation_key="auto_raise_charge_limit",
        setting="auto_raise_enabled",
        default=False,
        entity_category=EntityCategory.CONFIG,
    ),
    PlannerSwitchDescription(
        key="preconditioning_enabled",
        translation_key="preconditioning_enabled",
        setting="preconditioning_enabled",
        default=False,
        entity_category=EntityCategory.CONFIG,
    ),
    PlannerSwitchDescription(
        key="delayed_top_off_enabled",
        translation_key="delayed_top_off_enabled",
        setting="delayed_top_off_enabled",
        default=False,
        entity_category=EntityCategory.CONFIG,
    ),
    PlannerSwitchDescription(
        key="boost",
        translation_key="boost",
        setting="boost_enabled",
        restore=False,
        default=False,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up planner switches."""
    coordinator: ChargePlanCoordinator = entry.runtime_data
    async_add_entities(PlannerSwitch(coordinator, description) for description in SWITCHES)


class SwitchRestoreData(ExtraStoredData):
    """Persisted switch value used when the last state is unavailable."""

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def as_dict(self) -> dict[str, bool]:
        return {"enabled": self.enabled}


class PlannerSwitch(ChargePlanEntity, SwitchEntity, RestoreEntity):
    """A planner control switch."""

    entity_description: PlannerSwitchDescription

    def __init__(
        self,
        coordinator: ChargePlanCoordinator,
        description: PlannerSwitchDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._config_entity = True
        setattr(coordinator.settings, description.setting, description.default)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self.entity_description.restore:
            extra = await self.async_get_last_extra_data()
            last_state = await self.async_get_last_state()
            enabled = self.entity_description.default
            if extra is not None and "enabled" in extra.as_dict():
                enabled = bool(extra.as_dict()["enabled"])
            elif last_state is not None and last_state.state not in {
                STATE_UNAVAILABLE,
                STATE_UNKNOWN,
            }:
                enabled = last_state.state == STATE_ON
            setattr(self.coordinator.settings, self.entity_description.setting, enabled)
        else:
            setattr(self.coordinator.settings, self.entity_description.setting, False)

    @property
    def is_on(self) -> bool:
        if self.entity_description.setting == "boost_enabled":
            return self.coordinator.settings.boost_enabled
        return bool(getattr(self.coordinator.settings, self.entity_description.setting))

    @property
    def extra_restore_state_data(self) -> ExtraStoredData:
        return SwitchRestoreData(self.is_on)

    async def async_turn_on(self, **kwargs: Any) -> None:
        setattr(self.coordinator.settings, self.entity_description.setting, True)
        self.coordinator.request_recalculate()
        await self.coordinator.async_request_refresh()
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        setattr(self.coordinator.settings, self.entity_description.setting, False)
        self.coordinator.request_recalculate()
        await self.coordinator.async_request_refresh()
        self.async_write_ha_state()
