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


def _key_paths(value: object, prefix: str = "") -> set[str]:
    paths: set[str] = set()
    if isinstance(value, dict):
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            paths.add(path)
            paths.update(_key_paths(child, path))
    return paths


def _check_step_descriptions(name: str, flow: str, steps: dict, errors: list[str]) -> None:
    for step in REQUIRED_STEPS:
        payload = steps.get(step)
        if not isinstance(payload, dict):
            errors.append(f"{name} missing {flow}.step.{step}")
            continue
        data = payload.get("data")
        descriptions = payload.get("data_description")
        if not isinstance(data, dict) or not data:
            errors.append(f"{name} {flow}.step.{step} is missing data labels")
            continue
        if not isinstance(descriptions, dict):
            errors.append(f"{name} {flow}.step.{step} is missing data_description")
            continue
        missing = sorted(set(data) - set(descriptions))
        extra = sorted(set(descriptions) - set(data))
        empty = sorted(
            key
            for key, text in descriptions.items()
            if not isinstance(text, str) or not text.strip()
        )
        if missing:
            errors.append(
                f"{name} {flow}.step.{step} data_description missing: {', '.join(missing)}"
            )
        if extra:
            errors.append(
                f"{name} {flow}.step.{step} data_description extra: {', '.join(extra)}"
            )
        if empty:
            errors.append(
                f"{name} {flow}.step.{step} data_description empty: {', '.join(empty)}"
            )


def main() -> int:
    errors: list[str] = []
    loaded: dict[str, dict] = {}
    for name in ("en.json", "nl.json"):
        path = TRANSLATIONS / name
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as err:  # noqa: BLE001
            errors.append(f"{name} is not valid JSON: {err}")
            continue
        loaded[name] = data
        for step in REQUIRED_STEPS:
            if step not in data.get("config", {}).get("step", {}):
                errors.append(f"{name} missing config.step.{step}")
        _check_step_descriptions(name, "config", data.get("config", {}).get("step", {}), errors)
        _check_step_descriptions(name, "options", data.get("options", {}).get("step", {}), errors)
        for platform, keys in REQUIRED_ENTITIES.items():
            entities = data.get("entity", {}).get(platform, {})
            for key in keys:
                if key not in entities:
                    errors.append(f"{name} missing entity.{platform}.{key}")
    if "en.json" in loaded and "nl.json" in loaded:
        english = _key_paths(loaded["en.json"])
        dutch = _key_paths(loaded["nl.json"])
        missing_nl = sorted(english - dutch)
        missing_en = sorted(dutch - english)
        if missing_nl:
            errors.append("nl.json missing keys: " + ", ".join(missing_nl))
        if missing_en:
            errors.append("en.json missing keys: " + ", ".join(missing_en))
    if errors:
        print("Translation validation failed:")
        for error in errors:
            print(f" - {error}")
        return 1
    print("Translation validation passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
