# AGENTS.md

Rules for anyone (human or AI agent) who changes ChargePlan. They come from Home Assistant core-maintainer reviews of the HACS default-store submission (hacs/default#17392). Check every rule before you open or merge a merge request.

Project goals and how they are measured: `docs/project-goals.md`.

## Standards
Official Home Assistant and HACS docs take precedence over the project-specific rules below. When those rules are silent or in doubt, follow the official pages and update this file.

- Integration Quality Scale: https://developers.home-assistant.io/docs/core/integration-quality-scale/
- Config entries, config flow, options flow, reconfigure, repairs, entities, coordinator, actions, diagnostics, translations: https://developers.home-assistant.io
- Recent deprecations: https://developers.home-assistant.io/blog
- HACS publishing: https://hacs.xyz/docs/publish/start , https://hacs.xyz/docs/publish/integration , https://hacs.xyz/docs/publish/include , https://hacs.xyz/docs/publish/action
- Self-assessment: `custom_components/chargeplan/quality_scale.yaml`. Mark a rule `todo` when it is not fully met.

Machine-checked rules live in `scripts/check_review_rules.py`, `scripts/validate_translations.py`, ruff, pytest, hassfest, HACS, and `scripts/check_coverage.py`. GitLab CI runs them.

## 1. Act on other entities once per intent
- **once-per-intent / bounded-retry / no rewrite of unchanged values:** `tests/test_hacs_review_regressions.py`, `tests/test_command_confirmation.py`, `tests/test_review_rules.py`.
- **intent identity and tracker reset:** `tests/test_intent_tracker.py`, `tests/test_hacs_review_regressions.py`.
- **manual override and pre-existing state:** `tests/test_hacs_review_regressions.py`.
- **turn off only what ChargePlan started; ownership survives restart, moved windows, entity change:** `tests/test_hacs_review_regressions.py`.
- **climate mode option with fallback:** `tests/test_hacs_review_regressions.py`.
- The coordinator can run every few seconds (event-driven on fast sensors such as a P1 meter). Assume that for all code that runs per cycle.
- When you fix one point, re-check all earlier review points. Apply a fix to every similar place in the same round.

## Review lessons
- **restore original charger current and phase on definitive release; not on reload; skip unknown or user-changed values:** `tests/test_release_and_privacy.py`.
- **redact identifying diagnostics:** `tests/test_review_rules.py` (`test_every_config_key_is_redacted_or_allowlisted`, `test_diagnostics_redact_every_identifying_config_value`).
- **derive currency from the source entity, otherwise `hass.config`; no hardcoded EUR in source:** `tests/test_release_and_privacy.py`, `scripts/check_review_rules.py`.
- **`async_remove_entry` deletes every Store the integration creates:** `tests/test_review_rules.py`.
- **serialize the control loop with a lock:** `tests/test_release_and_privacy.py`.
- **no hardcoded owner device entity ids (Zaptec, Polestar) in source:** `scripts/check_review_rules.py`.
- **public interfaces of other integrations only:** `scripts/check_review_rules.py`.
- **never write user YAML or dashboards:** `scripts/check_review_rules.py`.
- Claim only hardware that is actually tested.
- Once ChargePlan is listed in HACS, the README install section leads with searching ChargePlan in HACS.

## 2. Disk writes
- **Save Store data only when a stored value changed; never per coordinator cycle:** `tests/test_hacs_review_regressions.py`, `tests/test_review_rules.py`.

## 3. Per-cycle hygiene
- **no repeated service calls, disk writes, or unchanged entity writes per cycle:** `tests/test_review_rules.py`, `tests/test_hacs_review_regressions.py`.
- Repeated info/warning logs and issue-registry create/delete stay once per condition. Prefer a behavioural test when you touch that path.

## 4. Flows
- **repairs fix flow starts with `issue_id`, `async_step_init` only awaits `async_step_confirm`, translations use `issues.<id>.fix_flow.step.confirm`:** `tests/test_hacs_review_regressions.py`, `scripts/check_review_rules.py`, `scripts/validate_translations.py`.
- **optional fields use `suggested_value`, not `default=`:** `scripts/check_review_rules.py`, `tests/test_hacs_review_regressions.py`.
- **reconfigure uses `async_update_reload_and_abort` with unique_id checks:** `scripts/check_review_rules.py`, `tests/test_config_flow.py`.
- **options reload uses `OptionsFlowWithReload` and no update listener:** `scripts/check_review_rules.py`.
- Every config, options, reconfigure and repair step handles its first input correctly and has translations, abort and error strings. Covered in part by `tests/test_config_flow.py` and `scripts/validate_translations.py`; still review new steps by hand.

## 5. Locations and entities
- **zones other than `zone.home`, including `in_zones`:** `tests/test_review_rules.py`, `tests/test_hacs_review_regressions.py`, `tests/test_presence.py`.
- **`has_entity_name`, `translation_key`, stable unique_ids, device info, `entity_category`:** `scripts/check_review_rules.py`, `tests/test_entities.py`.
- **no `state_class` without a matching unit; monetary totals use `total`:** `scripts/check_review_rules.py`, `tests/test_entities.py`. Mention removed state classes in the CHANGELOG.
- **coordinators live on `entry.runtime_data`:** `scripts/check_review_rules.py`.
- **service failures caught as `HomeAssistantError`:** `scripts/check_review_rules.py`, `tests/test_hacs_review_regressions.py`.

## 6. Versions, translations and tooling
- **minimum HA 2026.10 in `hacs.json`, matching pytest pin, deprecation warnings as errors:** `scripts/check_review_rules.py`.
- **guard APIs newer than the minimum (`config_entry_id`):** `scripts/check_review_rules.py`.
- **no blocking I/O in the event loop:** `scripts/check_review_rules.py`, ruff `ASYNC`.
- **`translations/en.json` is the source; no `strings.json`; all 25 languages have the same keys and placeholders:** `scripts/validate_translations.py`, `scripts/check_review_rules.py`.
- Write natural, idiomatic translation text that matches Home Assistant's own terminology per language.

## 7. Tests
- **`tests/test_hacs_review_regressions.py` keeps one named test per review point; never remove one:** `scripts/check_review_rules.py`. Add a test there for every new review point.
- Keep ruff, pytest, hassfest, HACS, translation validation, review-rule checks, and coverage above 95% overall and per module green.

## 8. Release and review
- Bump `manifest.json`, add a dated CHANGELOG section, tag `vX.Y.Z`, and wait for a green GitHub Validate run on that commit.
- In the HACS PR, update only the three links and re-request review. No extra comments or pings.
- Credit reviewers in the README Credits section and the CHANGELOG, not in codeowners or Co-authored-by.
