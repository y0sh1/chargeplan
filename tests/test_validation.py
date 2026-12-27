"""HACS, manifest, and translation validation."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_validation_scripts() -> None:
    for script in (
        "scripts/validate_hacs.py",
        "scripts/validate_translations.py",
        "scripts/validate_hassfest.py",
    ):
        result = subprocess.run(
            [sys.executable, str(ROOT / script)],
            check=False,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stdout + result.stderr
