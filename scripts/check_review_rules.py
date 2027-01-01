#!/usr/bin/env python3
"""Static checks for ChargePlan review rules that do not need Home Assistant."""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = ROOT / "custom_components" / "chargeplan"
TESTS = ROOT / "tests"

MIN_HA = "2026.10.0"
PYTEST_HA_PIN = "pytest-homeassistant-custom-component==0.13.375"
LANGUAGES = {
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
OWNER_ENTITY_ID = re.compile(
    r"\b(?:sensor|switch|number|binary_sensor|device_tracker|climate|select|button)"
    r"\.(?:zaptec|polestar)[a-z0-9_]*\b",
    re.IGNORECASE,
)
BLOCKING_CALLS = {
    "open",
    "sleep",
}
BLOCKING_ATTRS = {
    "read_text",
    "write_text",
    "read_bytes",
    "write_bytes",
    "open",
}
YAML_MARKERS = (
    "configuration.yaml",
    "ui-lovelace",
    "lovelace.yaml",
    "yaml.dump",
    "yaml.safe_dump",
)
REQUIRED_REVIEW_TESTS = (
    "test_review1_climate_uses_configured_mode_not_always_heat",
    "test_review1_climate_command_is_not_resent_each_cycle",
    "test_review1_climate_service_errors_are_handled",
    "test_review1_only_turns_off_climate_chargeplan_started",
    "test_review1_custom_zone_matches_tracker_zone_name",
    "test_review1_charger_current_and_phase_not_rewritten_each_cycle",
    "test_review1_optional_fields_use_suggested_value_and_can_be_cleared",
    "test_review2_repairs_flow_starts_with_issue_id_and_shows_confirm_form",
    "test_review2_ownership_survives_moved_calendar_event",
    "test_review2_ownership_survives_restart",
    "test_review2_changing_entity_stops_the_one_chargeplan_started",
    "test_review3_climate_turned_off_by_user_during_window_stays_off",
    "test_review3_no_repeated_start_while_car_is_slow_to_report",
    "test_review3_no_storage_save_on_repeated_stop_or_start_without_change",
    "test_review3_moved_window_end_updates_started_for_once",
    "test_review3_charger_storage_saves_only_when_ownership_changes",
    "test_review3_slow_charger_current_is_not_rewritten_each_cycle",
    "test_review4_charge_limit_raises_again_for_a_later_event",
    "test_review4_boost_starts_charging_after_manual_stop",
    "test_review4_boost_starts_charging_after_unconfirmed_starts",
    "test_review4_precon_already_on_then_user_off_stays_off",
    "test_review_diagnostics_redact_car_name",
    "test_review_power_underread_is_untrusted",
    "test_review_precon_is_bound_to_calendar_event",
)


def _py_files(root: Path) -> list[Path]:
    return sorted(path for path in root.rglob("*.py") if path.is_file())


def _parse(path: Path) -> ast.AST:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _docstring_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if (
            node.body
            and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
            and isinstance(node.body[0].value.value, str)
        ):
            ids.add(id(node.body[0].value))
    return ids


def _eur_is_symbol_map(tree: ast.AST, target: ast.Constant) -> bool:
    """Allow EUR only as the replacement for the euro symbol."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr == "replace"):
            continue
        args = list(node.args)
        if (
            len(args) >= 2
            and isinstance(args[0], ast.Constant)
            and args[0].value == "€"
            and args[1] is target
        ):
            return True
    return False


def check_no_hardcoded_eur(errors: list[str]) -> None:
    currency = re.compile(r"^EUR(?:/[\w]+)?$")
    for path in _py_files(INTEGRATION):
        tree = _parse(path)
        docstrings = _docstring_ids(tree)
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                continue
            if id(node) in docstrings:
                continue
            if not currency.fullmatch(node.value):
                continue
            if path.name == "helpers.py" and node.value == "EUR" and _eur_is_symbol_map(tree, node):
                continue
            errors.append(
                f"{path.relative_to(ROOT)}:{node.lineno} hardcodes currency {node.value!r}"
            )


def check_no_owner_entity_ids(errors: list[str]) -> None:
    for path in _py_files(INTEGRATION):
        tree = _parse(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                match = OWNER_ENTITY_ID.search(node.value)
                if match:
                    errors.append(
                        f"{path.relative_to(ROOT)}:{node.lineno} hardcodes owner entity id "
                        f"{match.group(0)!r}"
                    )


def check_no_blocking_io(errors: list[str]) -> None:
    for path in _py_files(INTEGRATION):
        tree = _parse(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name in {"requests", "urllib.request", "subprocess"}:
                        errors.append(
                            f"{path.relative_to(ROOT)}:{node.lineno} imports blocking module "
                            f"{alias.name}"
                        )
            if isinstance(node, ast.ImportFrom) and node.module in {
                "requests",
                "urllib.request",
                "subprocess",
            }:
                errors.append(
                    f"{path.relative_to(ROOT)}:{node.lineno} imports blocking module {node.module}"
                )
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name) and func.id in BLOCKING_CALLS:
                errors.append(
                    f"{path.relative_to(ROOT)}:{node.lineno} uses blocking call {func.id}()"
                )
            if isinstance(func, ast.Attribute) and func.attr in BLOCKING_ATTRS:
                errors.append(
                    f"{path.relative_to(ROOT)}:{node.lineno} uses blocking call .{func.attr}()"
                )


def check_public_interfaces(errors: list[str]) -> None:
    for path in _py_files(INTEGRATION):
        tree = _parse(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                if node.module.startswith("custom_components.") and not node.module.startswith(
                    "custom_components.chargeplan"
                ):
                    errors.append(
                        f"{path.relative_to(ROOT)}:{node.lineno} imports another custom integration"
                    )
                if node.module.startswith("homeassistant.components."):
                    parts = node.module.split(".")
                    if any(part.startswith("_") for part in parts):
                        errors.append(
                            f"{path.relative_to(ROOT)}:{node.lineno} imports private module "
                            f"{node.module}"
                        )
                for alias in node.names:
                    if alias.name.startswith("_"):
                        errors.append(
                            f"{path.relative_to(ROOT)}:{node.lineno} imports private name "
                            f"{alias.name}"
                        )


def check_no_yaml_or_dashboard_writes(errors: list[str]) -> None:
    for path in _py_files(INTEGRATION):
        text = path.read_text(encoding="utf-8")
        for marker in YAML_MARKERS:
            if marker in text:
                errors.append(f"{path.relative_to(ROOT)} writes or references {marker}")


def check_optional_fields_use_suggested_value(errors: list[str]) -> None:
    path = INTEGRATION / "config_flow.py"
    tree = _parse(path)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr == "Optional"):
            continue
        for keyword in node.keywords:
            if keyword.arg == "default":
                errors.append(
                    f"config_flow.py:{node.lineno} optional field uses default=; "
                    "use suggested_value"
                )


def check_flow_structure(errors: list[str]) -> None:
    config_flow = (INTEGRATION / "config_flow.py").read_text(encoding="utf-8")
    init_py = (INTEGRATION / "__init__.py").read_text(encoding="utf-8")
    repairs = (INTEGRATION / "repairs.py").read_text(encoding="utf-8")
    if "async_update_reload_and_abort" not in config_flow:
        errors.append("reconfigure must use async_update_reload_and_abort")
    if "OptionsFlowWithReload" not in config_flow:
        errors.append("options flow must use OptionsFlowWithReload")
    if "async_add_update_listener" in config_flow or "async_add_update_listener" in init_py:
        errors.append("do not add an update listener next to OptionsFlowWithReload")
    if "entry.runtime_data" not in init_py:
        errors.append("coordinator must live on entry.runtime_data")
    if "async_step_confirm" not in repairs:
        errors.append("repairs fix flow must use async_step_confirm")
    tree = _parse(INTEGRATION / "repairs.py")
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "async_step_init":
            returns_confirm = any(
                isinstance(child, ast.Return)
                and isinstance(child.value, ast.Await)
                and isinstance(child.value.value, ast.Call)
                and isinstance(child.value.value.func, ast.Attribute)
                and child.value.value.func.attr == "async_step_confirm"
                for child in node.body
            )
            if not returns_confirm:
                errors.append("repairs async_step_init must return await async_step_confirm()")


def check_entity_conventions(errors: list[str]) -> None:
    entity = (INTEGRATION / "entity.py").read_text(encoding="utf-8")
    if "_attr_has_entity_name = True" not in entity:
        errors.append("entities must set has_entity_name")
    if "_attr_translation_key" not in entity or "_attr_unique_id" not in entity:
        errors.append("entities must set translation_key and unique_id")
    sensor = _parse(INTEGRATION / "sensor.py")
    for node in ast.walk(sensor):
        if not isinstance(node, ast.Call):
            continue
        keywords = {kw.arg: kw.value for kw in node.keywords if kw.arg}
        if "state_class" not in keywords:
            continue
        has_unit = "native_unit_of_measurement" in keywords
        device = keywords.get("device_class")
        monetary = isinstance(device, ast.Attribute) and device.attr == "MONETARY"
        if not has_unit and not monetary:
            errors.append("sensor.py state_class requires a matching unit")
        state = keywords["state_class"]
        if monetary and not (isinstance(state, ast.Attribute) and state.attr == "TOTAL"):
            errors.append("monetary totals must use SensorStateClass.TOTAL")


def check_service_errors(errors: list[str]) -> None:
    for path in _py_files(INTEGRATION):
        text = path.read_text(encoding="utf-8")
        if "services.async_call" not in text:
            continue
        if "HomeAssistantError" not in text:
            errors.append(f"{path.relative_to(ROOT)} calls services without HomeAssistantError")


def check_versions(errors: list[str]) -> None:
    hacs = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
    if hacs.get("homeassistant") != MIN_HA:
        errors.append(f"hacs.json homeassistant must be {MIN_HA}")
    requirements = (ROOT / "requirements_test.txt").read_text(encoding="utf-8")
    if PYTEST_HA_PIN not in requirements:
        errors.append(f"requirements_test.txt must pin {PYTEST_HA_PIN}")
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    if "error::DeprecationWarning" not in pyproject:
        errors.append("pytest must treat DeprecationWarning as error")
    if (INTEGRATION / "strings.json").exists() or (ROOT / "strings.json").exists():
        errors.append("strings.json must not exist; translations/en.json is the source")


def check_translations(errors: list[str]) -> None:
    translations = INTEGRATION / "translations"
    files = {path.stem for path in translations.glob("*.json")}
    if files != LANGUAGES:
        errors.append(
            "translation languages mismatch: "
            f"missing={sorted(LANGUAGES - files)} extra={sorted(files - LANGUAGES)}"
        )
    english_path = translations / "en.json"
    if not english_path.exists():
        errors.append("translations/en.json is required")
        return
    english = json.loads(english_path.read_text(encoding="utf-8"))

    def keys(value: object, prefix: str = "") -> set[str]:
        found: set[str] = set()
        if isinstance(value, dict):
            for key, child in value.items():
                path = f"{prefix}.{key}" if prefix else str(key)
                found.add(path)
                found.update(keys(child, path))
        return found

    english_keys = keys(english)
    for language in sorted(LANGUAGES - {"en"}):
        path = translations / f"{language}.json"
        if not path.exists():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        other = keys(data)
        missing = sorted(english_keys - other)
        extra = sorted(other - english_keys)
        if missing:
            errors.append(f"{language}.json missing keys: {', '.join(missing[:8])}")
        if extra:
            errors.append(f"{language}.json extra keys: {', '.join(extra[:8])}")
    delayed = (
        english.get("issues", {})
        .get("delayed_top_off_available", {})
        .get("fix_flow", {})
        .get("step", {})
    )
    if "confirm" not in delayed:
        errors.append("en.json missing issues.delayed_top_off_available.fix_flow.step.confirm")


def check_review_tests_kept(errors: list[str]) -> None:
    path = TESTS / "test_hacs_review_regressions.py"
    text = path.read_text(encoding="utf-8")
    for name in REQUIRED_REVIEW_TESTS:
        if f"def {name}(" not in text:
            errors.append(f"missing review regression test {name}")


def check_source_freshness(errors: list[str]) -> None:
    freshness = INTEGRATION / "source_freshness.py"
    if not freshness.exists():
        errors.append("source_freshness.py must define the central source freshness model")
        return
    text = freshness.read_text(encoding="utf-8")
    for token in ("class SourceTracker", "FRESH", "STALE", "MISSING"):
        if token not in text:
            errors.append(f"source_freshness.py must define {token}")
    coordinator = (INTEGRATION / "coordinator.py").read_text(encoding="utf-8")
    if "SourceTracker" not in coordinator:
        errors.append("coordinator.py must read sources through SourceTracker")
    charger = (INTEGRATION / "charger_controller.py").read_text(encoding="utf-8")
    if "async_delay_save" not in charger:
        errors.append("charger_controller.py must delay-save frequent store updates")


def check_missing_state_helper(errors: list[str]) -> None:
    helpers = (INTEGRATION / "helpers.py").read_text(encoding="utf-8")
    if "def state_is_missing(" not in helpers:
        errors.append("helpers.py must define state_is_missing for unavailable/unknown")
    for name in ("presence.py", "charger_controller.py", "preconditioning.py"):
        text = (INTEGRATION / name).read_text(encoding="utf-8")
        if "state_is_missing" not in text:
            errors.append(f"{name} must use state_is_missing")


def check_newer_api_guard(errors: list[str]) -> None:
    text = (INTEGRATION / "upgrade_notice.py").read_text(encoding="utf-8")
    if "config_entry_id" in text and "inspect.signature" not in text:
        errors.append("config_entry_id must be guarded for Home Assistant versions that lack it")


def validate() -> list[str]:
    errors: list[str] = []
    check_no_hardcoded_eur(errors)
    check_no_owner_entity_ids(errors)
    check_no_blocking_io(errors)
    check_public_interfaces(errors)
    check_no_yaml_or_dashboard_writes(errors)
    check_optional_fields_use_suggested_value(errors)
    check_flow_structure(errors)
    check_entity_conventions(errors)
    check_service_errors(errors)
    check_versions(errors)
    check_translations(errors)
    check_review_tests_kept(errors)
    check_newer_api_guard(errors)
    check_missing_state_helper(errors)
    check_source_freshness(errors)
    return errors


def main() -> int:
    errors = validate()
    if errors:
        print("Review-rule validation failed:")
        for error in errors:
            print(f" - {error}")
        return 1
    print("Review-rule validation passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
