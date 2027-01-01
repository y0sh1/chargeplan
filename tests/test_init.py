"""Smoke tests for package import and JSON metadata."""

from __future__ import annotations

import json
from pathlib import Path

from custom_components.chargeplan.const import DOMAIN

ROOT = Path(__file__).resolve().parents[1]


def test_import_package() -> None:
    """The integration package imports cleanly."""
    import custom_components.chargeplan as package

    assert package.DOMAIN == DOMAIN


def test_manifest_and_hacs_metadata() -> None:
    """Manifest and HACS files contain the required fields."""
    manifest = json.loads(
        (ROOT / "custom_components/chargeplan/manifest.json").read_text(encoding="utf-8")
    )
    hacs = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
    assert manifest["domain"] == "chargeplan"
    assert manifest["config_flow"] is True
    assert manifest["single_config_entry"] is False
    assert manifest["iot_class"] == "local_polling"
    assert manifest["integration_type"] == "device"
    assert manifest["version"] == "0.2.3"
    assert hacs["name"] == "ChargePlan"
    assert hacs["homeassistant"] == "2026.10.0"
