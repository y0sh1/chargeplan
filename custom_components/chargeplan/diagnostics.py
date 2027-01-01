"""Diagnostics support for ChargePlan."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .coordinator import ChargePlanCoordinator
from .helpers import merged_config

TO_REDACT = {
    "title",
    "car_name",
    "location_entity",
    "home_zone",
    "calendar_entity",
    "calendar_keyword",
    "calendar_summary",
    "summary",
    "description",
    "soc_sensor",
    "connection_sensor",
    "charger_switch",
    "charger_power_sensor",
    "charger_current_entity",
    "phase_mode_entity",
    "price_sensor",
    "car_charge_limit_entity",
    "car_charge_timer_entity",
    "precondition_keyword",
    "p1_net_power_sensor",
    "p1_import_power_sensor",
    "p1_export_power_sensor",
    "pv_power_sensor",
    "precondition_entity",
    "entity_id",
    "latitude",
    "longitude",
    "gps",
    "gps_accuracy",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry with identifying data redacted."""
    coordinator: ChargePlanCoordinator | None = getattr(entry, "runtime_data", None)
    snapshot = coordinator.snapshot if coordinator else None
    settings = coordinator.settings if coordinator else None
    chargers = hass.data.get(DOMAIN, {}).get("chargers", {})
    charger_dump = [
        {
            "entity_id": entity_id,
            "claims": sorted(claim.claims),
            "owner": claim.owner,
            "conflict": claim.conflict,
        }
        for entity_id, claim in chargers.items()
    ]
    payload = {
        "entry": {
            "title": entry.title,
            "data": merged_config(entry),
            "options": dict(entry.options),
        },
        "settings": None
        if settings is None
        else {
            "planner_enabled": settings.planner_enabled,
            "solar_enabled": settings.solar_enabled,
            "negative_price_enabled": settings.negative_price_enabled,
            "auto_raise_enabled": settings.auto_raise_enabled,
            "preconditioning_enabled": settings.preconditioning_enabled,
            "delayed_top_off_enabled": settings.delayed_top_off_enabled,
            "boost_enabled": settings.boost_enabled,
            "fallback_min_soc": settings.fallback_min_soc,
            "max_current": settings.max_current,
            "boost_target_soc": settings.boost_target_soc,
        },
        "planner": None
        if snapshot is None
        else {
            "mode": snapshot.mode,
            "target_soc": snapshot.target_soc,
            "deadline": snapshot.deadline.isoformat() if snapshot.deadline else None,
            "planned_slots": snapshot.planned_slots,
            "estimated_cost": snapshot.estimated_cost,
            "surplus_w": snapshot.surplus_w,
            "charge_limit_warning": snapshot.charge_limit_warning,
            "charge_limit_reason": snapshot.charge_limit_reason,
            "home_and_plugged": snapshot.home_and_plugged,
            "failsafe_active": snapshot.failsafe_active,
            "failsafe_reason": snapshot.failsafe_reason,
            "preconditioning": snapshot.preconditioning,
            "hold_soc": snapshot.hold_soc,
            "top_off_start": snapshot.top_off_start.isoformat()
            if snapshot.top_off_start
            else None,
            "warnings": snapshot.warnings,
            "adapter": snapshot.adapter,
            "calendar_summary": snapshot.calendar_summary,
            "soc": snapshot.soc,
            "soc_stale": snapshot.soc_stale,
        },
        "chargers": charger_dump,
    }
    return async_redact_data(payload, TO_REDACT)
