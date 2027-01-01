#!/usr/bin/env python3
"""Validate HACS metadata, manifest fields, and repository layout."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = ROOT / "custom_components" / "chargeplan"

REQUIRED_MANIFEST = {
    "domain": "chargeplan",
    "config_flow": True,
    "iot_class": "local_polling",
    "single_config_entry": False,
}
REQUIRED_MANIFEST_KEYS = [
    "domain",
    "name",
    "version",
    "codeowners",
    "documentation",
    "issue_tracker",
    "config_flow",
    "iot_class",
]
REQUIRED_FILES = [
    INTEGRATION / "__init__.py",
    INTEGRATION / "manifest.json",
    INTEGRATION / "const.py",
    INTEGRATION / "config_flow.py",
    INTEGRATION / "coordinator.py",
    INTEGRATION / "planner.py",
    INTEGRATION / "solar.py",
    INTEGRATION / "calendar_parser.py",
    INTEGRATION / "charger_controller.py",
    INTEGRATION / "preconditioning.py",
    INTEGRATION / "diagnostics.py",
    INTEGRATION / "sensor.py",
    INTEGRATION / "switch.py",
    INTEGRATION / "binary_sensor.py",
    INTEGRATION / "number.py",
    INTEGRATION / "button.py",
    INTEGRATION / "price_adapters" / "__init__.py",
    INTEGRATION / "price_adapters" / "base.py",
    INTEGRATION / "price_adapters" / "zonneplan.py",
    INTEGRATION / "price_adapters" / "tibber.py",
    INTEGRATION / "price_adapters" / "nordpool.py",
    INTEGRATION / "price_adapters" / "generic.py",
    INTEGRATION / "translations" / "en.json",
    INTEGRATION / "quality_scale.yaml",
    INTEGRATION / "translations" / "nl.json",
    ROOT / "hacs.json",
    ROOT / "README.md",
    ROOT / "LICENSE",
]


def main() -> int:
    errors: list[str] = []
    for path in REQUIRED_FILES:
        if not path.exists():
            errors.append(f"Missing required file: {path.relative_to(ROOT)}")

    hacs = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
    if hacs.get("name") != "ChargePlan":
        errors.append("hacs.json name must be 'ChargePlan'")
    if not hacs.get("homeassistant"):
        errors.append("hacs.json must set a minimum Home Assistant version")

    manifest = json.loads((INTEGRATION / "manifest.json").read_text(encoding="utf-8"))
    for key in REQUIRED_MANIFEST_KEYS:
        if key not in manifest:
            errors.append(f"manifest.json missing {key}")
    for key, expected in REQUIRED_MANIFEST.items():
        if manifest.get(key) != expected:
            errors.append(f"manifest.json {key} must be {expected!r}")
    version = str(manifest.get("version", ""))
    if version.count(".") != 2:
        errors.append("manifest.json version must be semantic x.y.z")

    if errors:
        print("HACS validation failed:")
        for error in errors:
            print(f" - {error}")
        return 1
    print("HACS validation passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
