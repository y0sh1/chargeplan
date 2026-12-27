"""Smoke tests for package import and JSON metadata."""

from __future__ import annotations

import json
from pathlib import Path

from custom_components.ev_charge_planner.const import DOMAIN

ROOT = Path(__file__).resolve().parents[1]


def test_import_package() -> None:
    """The integration package imports cleanly."""
    import custom_components.ev_charge_planner as package

    assert package.DOMAIN == DOMAIN


def test_manifest_and_hacs_metadata() -> None:
    """Manifest and HACS files contain the required fields."""
    manifest = json.loads(
        (ROOT / "custom_components/ev_charge_planner/manifest.json").read_text(encoding="utf-8")
    )
    hacs = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
    assert manifest["domain"] == "ev_charge_planner"
    assert manifest["config_flow"] is True
    assert manifest["single_config_entry"] is False
    assert manifest["iot_class"] == "local_polling"
    assert hacs["name"] == "EV Charge Planner"
    assert hacs["homeassistant"]
