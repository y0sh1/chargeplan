#!/usr/bin/env python3
"""Lightweight hassfest-style checks for the custom integration."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = ROOT / "custom_components" / "chargeplan"


def main() -> int:
    errors: list[str] = []
    manifest = json.loads((INTEGRATION / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("domain") != INTEGRATION.name:
        errors.append("manifest domain must match the integration directory")
    if manifest.get("config_flow") is not True:
        errors.append("config_flow must be true")
    if not (INTEGRATION / "config_flow.py").exists():
        errors.append("config_flow.py is required when config_flow is true")
    if not (INTEGRATION / "quality_scale.yaml").exists():
        errors.append("quality_scale.yaml is required")
    translations = INTEGRATION / "translations"
    translation_files = sorted(translations.glob("*.json"))
    if not (translations / "en.json").exists():
        errors.append("translations/en.json is required")
    for path in translation_files:
        json.loads(path.read_text(encoding="utf-8"))
    if errors:
        print("hassfest-style validation failed:")
        for error in errors:
            print(f" - {error}")
        return 1
    print("hassfest-style validation passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
