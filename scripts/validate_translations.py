#!/usr/bin/env python3
"""Validate translation JSON files and required keys."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRANSLATIONS = ROOT / "custom_components" / "ev_charge_planner" / "translations"
REQUIRED_STEPS = ["user", "charger", "prices", "calendar", "solar", "preconditioning"]
REQUIRED_ENTITIES = {
    "switch": [
        "planner_enabled",
        "solar_surplus_enabled",
        "negative_price_enabled",
        "auto_raise_charge_limit",
        "preconditioning_enabled",
        "boost",
    ],
    "sensor": [
        "charging_mode",
        "next_departure",
        "target_soc",
        "planned_schedule",
        "estimated_session_cost",
        "available_solar_surplus",
    ],
    "binary_sensor": [
        "charge_limit_warning",
        "car_home_and_plugged_in",
        "failsafe_active",
    ],
    "number": ["fallback_min_soc", "max_charging_current", "boost_target_soc"],
    "button": ["recalculate_schedule"],
}


def main() -> int:
    errors: list[str] = []
    for name in ("en.json", "nl.json"):
        path = TRANSLATIONS / name
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as err:  # noqa: BLE001
            errors.append(f"{name} is not valid JSON: {err}")
            continue
        for step in REQUIRED_STEPS:
            if step not in data.get("config", {}).get("step", {}):
                errors.append(f"{name} missing config.step.{step}")
        for platform, keys in REQUIRED_ENTITIES.items():
            entities = data.get("entity", {}).get(platform, {})
            for key in keys:
                if key not in entities:
                    errors.append(f"{name} missing entity.{platform}.{key}")
    if errors:
        print("Translation validation failed:")
        for error in errors:
            print(f" - {error}")
        return 1
    print("Translation validation passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
