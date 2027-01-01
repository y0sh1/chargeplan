# AGENTS.md

Rules for anyone (human or AI agent) who changes ChargePlan. They come from Home Assistant core-maintainer reviews of the HACS default-store submission (hacs/default#17392). Check every rule before you open or merge a merge request.

Project goals and how they are measured: `docs/project-goals.md`.

## KISS first
- Keep it simple. Prefer the simplest safe behaviour.
- Remove a fragile heuristic instead of adding guards around it.
- Do not add options, fallbacks, or trackers for every reviewer edge case. Fix a finding only if it is a real bug or an HA/HACS standards rule. Otherwise document the limit.
- Ask the owner before adding complexity.
- Each fix round reports what was removed as well as what was added.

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

## Review follow-up lessons
- **unavailable/unknown/missing previous state is never a real change:** handled in `helpers.state_is_missing` and used by presence, charger, preconditioning, and the coordinator. Tests: `tests/test_review_repros_pass1.py`, `tests/test_review_repros_pass2.py`.
- **Restore ignores unavailable/unknown; config entities stay available during source outages:** `switch.py`, `number.py`, `entity.py`. Tests: `test_restore_keeps_planner_and_max_current_during_source_outage`, `test_restore_cache_unavailable_keeps_planner_on`, `test_planner_switch_usable_when_source_unavailable`.
- **Missing optional inputs never stop the control loop:** coordinator `_sources_available`. Tests: `test_failsafe_when_price_sensor_unavailable`, `test_price_or_soc_outage_still_releases_claim_when_away`.
- **Persist every tracker/override across restart, bound to entity id:** charger store snapshot. Tests: `test_user_current_survives_reload`, `test_original_current_not_applied_to_swapped_entity`.
- **Clear ownership only on confirmed off; drop ownership on manual override:** charger and preconditioning controllers. Tests: `test_failed_stop_is_retried_when_stop_manual_off`, `test_climate_restarted_by_user_is_not_stopped`.
- **One final target per cycle, sent once. Master switch and away/idle gate every command:** coordinator limit raise. Tests: `test_limit_raise_once_on_slow_car_hold_failsafe`, `test_limit_not_raised_when_planner_off_or_away`.
- **Flows: selectors with ranges, validate current step only, every optional field clearable:** `config_flow.py`. Tests: `test_boost_target_validated`, `test_numeric_ranges_rejected`, `test_optional_text_and_number_fields_can_be_cleared`.
- **Price adapters scale by unit, None-check not falsy. Failing fetches back off. Time math in UTC:** adapters, coordinator calendar refresh, planner remaining time. Tests: `test_price_scale_follows_unit_not_magnitude`, `test_zero_price_slot_is_kept`, `test_calendar_failure_is_not_retried_every_cycle`, `test_dst_all_day_deadline_uses_real_elapsed_time`.
- **quality_scale claims match code. Read-only entities get no commands:** `quality_scale.yaml`, charger phase setter. Test: `test_readonly_phase_sensor_gets_no_commands`.
- **central source freshness with expiry:** `source_freshness.py`. Last-known values expire (P1 a few minutes, prices until the stored set is outdated). A stale SoC keeps the last fresh value for planning and display. Tests: `test_R4_p1_outage_ends_solar_charging`, `test_R5_soc_outage_does_not_overcharge`.
- **startup gate:** no commands after start or reload until required sources have been read once, except a real fail-safe. Tests: `test_R1_restart_midslot_source_loading_keeps_charging`, `test_R2_restart_keeps_user_stop`.
- **stale or missing data never resets trackers or user overrides:** coordinator intent reset requires fresh inputs. Tests: `test_R3_source_blip_midslot`, `test_R14_climate_restart`.
- **all retry paths bounded, including release and removal:** `ConfirmTracker`, max 3 sends. Tests: `test_R6_leave_home_slow_charger_bounded_stop`, `test_S4_second_car_not_blocked`, `test_R7_remove_entry_slow_charger_restores_current`.
- **limit tracker resets only on a new intent:** plug-in, Boost, or a new event/target. Test: `test_R10_user_lowered_limit_survives_slot_change`.
- **backoff for forced and deadline calendar refreshes; only the recalculate button skips it:** `test_R8_calendar_failure_backoff`, `test_S5_calendar_ok_after_all_day_deadline`.
- **`Store.async_delay_save` for frequent values; immediate save only for ownership or override changes:** `test_R15_solar_modulation_disk_writes`.
- **optional entity fields use `EntitySelector` and `suggested_value`; empty means omitted and cleared:** `test_S6_optional_entity_fields_use_picker`, `test_S7_optional_entity_clear_by_omission`.
- **one source of truth for options versus restored numbers; the option wins only when that option changed:** `test_R9_number_survives_restart`, `test_options_fallback_min_soc_applied`.
- **status entities stay available during fail-safe:** `test_R16_failsafe_state_visible_when_price_missing`.
- **quality_scale claims have tests:** `log-when-unavailable` is `test_R17_source_outage_is_logged_once`; `exception-translations` is exempt.
- **presence expiry must never leave an owned device uncontrolled:** keep the last known presence for control, and still stop an owned charger at the target. Test: `test_presence_expiry_still_stops_owned_charger_at_target`.
- **removal uses the bounded confirm loop and tests assert the device is off:** `test_R7_remove_entry_slow_charger_restores_current`, `test_remove_entry_retries_slow_charger_until_off`.
- **preconditioning is not turned off at window end; fail-safe stops an owned entity after the configured minutes:** `test_no_turn_off_at_window_end`, `test_failsafe_turns_off_at_35_minutes_if_still_owned`.
- **Never estimate SoC; only a fresh SoC ends a session; the car charge limit is the overshoot guard and ChargePlan never lowers it:** `test_stale_soc_does_not_stop_on_estimate`, `test_fresh_soc_at_target_stops`, `test_stale_soc_does_not_block_failsafe`, `test_stale_soc_still_sets_car_limit_to_target`.
- **a fresh gone reading beats stale presence:** `not_home` or unplugged releases the charger even if the other presence source expired. Test: `test_fresh_gone_releases_when_other_presence_expired`.
- **claims released only after confirmed off or bound exhausted:** `test_removal_keeps_claim_until_stop_bound`.
- **preconditioning ownership and fail-safe start are bound to the calendar event:** a new event starts its own window and fail-safe timer. Tests: `test_second_event_starts_precon_after_car_timer`, `test_second_event_resets_failsafe_while_climate_stays_on`.
- **Never rely on a device-side guard you do not set.** If the docs say the integration sets a limit, the code must do it. Otherwise the docs tell the user to set it.
- **Check README and CHANGELOG claims against the code before release.**
- Before every re-review request: independent reviewer on a different model.

## 8. Release and review
- Bump `manifest.json`, add a dated CHANGELOG section, tag `vX.Y.Z`, and wait for a green GitHub Validate run on that commit.
- In the HACS PR, update only the three links and re-request review. No extra comments or pings.
- Credit reviewers in the README Credits section and the CHANGELOG, not in codeowners or Co-authored-by.
