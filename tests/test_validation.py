"""HACS, manifest, and translation validation."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from scripts.validate_translations import (
    HASSFEST_LANGUAGES,
    TRANSLATIONS,
    translation_files,
    validate,
)

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_LANGUAGES = {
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


def test_validation_scripts() -> None:
    for script in (
        "scripts/validate_hacs.py",
        "scripts/validate_translations.py",
        "scripts/validate_hassfest.py",
        "scripts/check_review_rules.py",
    ):
        result = subprocess.run(
            [sys.executable, str(ROOT / script)],
            check=False,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stdout + result.stderr


def test_translation_files_cover_supported_languages() -> None:
    languages = {path.stem for path in translation_files()}
    assert languages == EXPECTED_LANGUAGES
    assert languages <= HASSFEST_LANGUAGES


def test_translations_match_english_keys_and_helper_texts() -> None:
    assert validate() == []
    english = json.loads((TRANSLATIONS / "en.json").read_text(encoding="utf-8"))
    for path in translation_files():
        data = json.loads(path.read_text(encoding="utf-8"))
        for flow in ("config", "options"):
            for step, payload in data[flow]["step"].items():
                if "data" not in payload:
                    continue
                assert set(payload["data"]) == set(payload["data_description"])
                assert set(payload["data"]) == set(english[flow]["step"][step]["data"])


def test_translations_keep_english_placeholders() -> None:
    english = json.loads((TRANSLATIONS / "en.json").read_text(encoding="utf-8"))
    english_title = english["issues"]["delayed_top_off_available"]["title"]
    assert "{name}" in english_title
    for path in translation_files():
        data = json.loads(path.read_text(encoding="utf-8"))
        assert "{name}" in data["issues"]["delayed_top_off_available"]["title"]
    assert validate() == []
