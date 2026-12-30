#!/usr/bin/env python3
"""Validate translation JSON files against the English source."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRANSLATIONS = ROOT / "custom_components" / "chargeplan" / "translations"
REQUIRED_STEPS = ["user", "charger", "prices", "calendar", "solar", "preconditioning", "top_off"]
REQUIRED_ENTITIES = {
    "switch": [
        "planner_enabled",
        "solar_surplus_enabled",
        "negative_price_enabled",
        "auto_raise_charge_limit",
        "preconditioning_enabled",
        "delayed_top_off_enabled",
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
# Home Assistant hassfest language codes used by this integration.
HASSFEST_LANGUAGES = {
    "bg",
    "ca",
    "cs",
    "da",
    "de",
    "el",
    "en",
    "es",
    "et",
    "fi",
    "fr",
    "hr",
    "hu",
    "it",
    "lt",
    "lv",
    "nb",
    "nl",
    "pl",
    "pt",
    "ro",
    "sk",
    "sl",
    "sv",
    "uk",
}


def _key_paths(value: object, prefix: str = "") -> set[str]:
    paths: set[str] = set()
    if isinstance(value, dict):
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            paths.add(path)
            paths.update(_key_paths(child, path))
    return paths


_PLACEHOLDER = re.compile(r"\{[^{}]+\}")


def _placeholders(value: str) -> set[str]:
    return set(_PLACEHOLDER.findall(value))


def _leaf_map(value: object, prefix: str = "") -> dict[str, str]:
    leaves: dict[str, str] = {}
    if isinstance(value, dict):
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            leaves.update(_leaf_map(child, path))
    elif isinstance(value, str):
        leaves[prefix] = value
    return leaves


def _leaf_strings(value: object, prefix: str = "") -> list[tuple[str, object]]:
    leaves: list[tuple[str, object]] = []
    if isinstance(value, dict):
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            leaves.extend(_leaf_strings(child, path))
    else:
        leaves.append((prefix, value))
    return leaves


def _check_non_empty_strings(name: str, data: object, errors: list[str]) -> None:
    for path, value in _leaf_strings(data):
        if not isinstance(value, str):
            errors.append(f"{name} {path} is not a string")
            continue
        if not value.strip():
            errors.append(f"{name} {path} is empty")
        if value != value.strip():
            errors.append(f"{name} {path} has leading or trailing spaces")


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


def translation_files() -> list[Path]:
    return sorted(TRANSLATIONS.glob("*.json"))


def validate() -> list[str]:
    errors: list[str] = []
    files = translation_files()
    if not files:
        return [f"no translation JSON files found in {TRANSLATIONS}"]

    loaded: dict[str, dict] = {}
    for path in files:
        name = path.name
        language = path.stem
        if language not in HASSFEST_LANGUAGES:
            errors.append(f"{name} uses a language code that hassfest does not accept")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as err:  # noqa: BLE001
            errors.append(f"{name} is not valid JSON: {err}")
            continue
        if not isinstance(data, dict):
            errors.append(f"{name} must contain a JSON object")
            continue
        loaded[name] = data
        for step in REQUIRED_STEPS:
            if step not in data.get("config", {}).get("step", {}):
                errors.append(f"{name} missing config.step.{step}")
        _check_step_descriptions(name, "config", data.get("config", {}).get("step", {}), errors)
        _check_step_descriptions(name, "options", data.get("options", {}).get("step", {}), errors)
        _check_non_empty_strings(name, data, errors)
        for platform, keys in REQUIRED_ENTITIES.items():
            entities = data.get("entity", {}).get(platform, {})
            for key in keys:
                if key not in entities:
                    errors.append(f"{name} missing entity.{platform}.{key}")
        fix_flow = (
            data.get("issues", {})
            .get("delayed_top_off_available", {})
            .get("fix_flow", {})
        )
        steps = fix_flow.get("step", {})
        if "confirm" not in steps:
            errors.append(f"{name} missing issues.delayed_top_off_available.fix_flow.step.confirm")
        if "init" in steps:
            errors.append(
                f"{name} still has issues.delayed_top_off_available.fix_flow.step.init"
            )
        abort = fix_flow.get("abort", {})
        if "entry_missing" not in abort:
            errors.append(
                f"{name} missing issues.delayed_top_off_available.fix_flow.abort.entry_missing"
            )
        if "reconfigure_successful" not in data.get("config", {}).get("abort", {}):
            errors.append(f"{name} missing config.abort.reconfigure_successful")

    english = loaded.get("en.json")
    if english is None:
        errors.append("en.json is required as the canonical translation source")
        return errors

    english_keys = _key_paths(english)
    english_leaves = _leaf_map(english)
    for name, data in loaded.items():
        if name == "en.json":
            continue
        keys = _key_paths(data)
        missing = sorted(english_keys - keys)
        extra = sorted(keys - english_keys)
        if missing:
            errors.append(f"{name} missing keys: " + ", ".join(missing))
        if extra:
            errors.append(f"{name} extra keys: " + ", ".join(extra))
        leaves = _leaf_map(data)
        for path, english_text in english_leaves.items():
            translated = leaves.get(path)
            if translated is None:
                continue
            if _placeholders(english_text) != _placeholders(translated):
                errors.append(
                    f"{name} {path} placeholders {sorted(_placeholders(translated))} "
                    f"do not match English {sorted(_placeholders(english_text))}"
                )
    return errors


def main() -> int:
    errors = validate()
    if errors:
        print("Translation validation failed:")
        for error in errors:
            print(f" - {error}")
        return 1
    print("Translation validation passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
