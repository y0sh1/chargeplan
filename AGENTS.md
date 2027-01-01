# AGENTS.md

Rules for anyone (human or AI agent) who changes ChargePlan. They come from Home Assistant core-maintainer reviews of the HACS default-store submission (hacs/default#17392). Check every rule before you open or merge a merge request.

## Standards
Official Home Assistant and HACS docs take precedence over the project-specific rules below. When those rules are silent or in doubt, follow the official pages and update this file.

- Integration Quality Scale: https://developers.home-assistant.io/docs/core/integration-quality-scale/
- Config entries, config flow, options flow, reconfigure, repairs, entities, coordinator, actions, diagnostics, translations: https://developers.home-assistant.io
- Recent deprecations: https://developers.home-assistant.io/blog
- HACS publishing: https://hacs.xyz/docs/publish/start , https://hacs.xyz/docs/publish/integration , https://hacs.xyz/docs/publish/include , https://hacs.xyz/docs/publish/action
- Self-assessment: `custom_components/chargeplan/quality_scale.yaml`. Mark a rule `todo` when it is not fully met.

## 1. Act on other entities once per intent
- Send each command (climate on, switch on/off, charger current/phases, car charge limit) once per window or intent. Never on every coordinator cycle.
- Command trackers are per intent. Intent identity is `(target entity, requested value/state, reason)`. Reason includes the calendar event id and end, planned slot, boost, or `stop_manual`.
- Any change of identity starts a fresh tracker: new requested value, new calendar event, boost on or off, plug-in, arriving home, or entity change.
- A manual override applies only within the same intent, and only when ChargePlan actually sent something or the window was already handled.
- Pre-existing state counts as handled. If climate or a switch was already on when the preconditioning window started, never send a start for that window.
- The coordinator can run every few seconds (event-driven on fast sensors such as a P1 meter). Assume that for all code that runs per cycle.
- Write values only when they change.
- Slow cloud cars (5+ minutes per poll): use the bounded confirm-and-retry. Wait the "Command confirmation time", retry at most 2 times, then warn once (`command_unconfirmed`). See "How ChargePlan sends commands" in the README.
- If an entity was seen in the requested state and later changed away, it is a manual override. Never re-send for that intent.
- Turn off only what ChargePlan started, and only if it is still on. Ownership must survive restarts, moved calendar windows and entity changes.
- Do not force a climate mode. Use the "Climate mode" option (default `turn_on`) with fallback.
- When you fix one point, re-check all earlier review points. Regressions caused extra review rounds before.
- Apply a fix to every similar place in the same round.

## Review lessons
- Restore original charger current and phase mode when ChargePlan definitively releases the charger. Do not restore on reload. Do not write an unknown value. Leave a value the user changed afterwards.
- Redact identifying data in diagnostics.
- Derive currency and units from the source entity, otherwise from `hass.config`.
- Delete this integration's storage files in `async_remove_entry`.
- Serialize the control loop with a lock.
- Claim only hardware that is actually tested.
- Use only public interfaces of other integrations.
- Never write user YAML or dashboards.
- Once ChargePlan is listed in HACS, the README install section leads with searching ChargePlan in HACS.

## 2. Disk writes
- Save `Store` data only when a stored value actually changed. Never per cycle (SD cards).
- Check every Store or file write, not only the one you touched.

## 3. Per-cycle hygiene
For all per-cycle code, check for: repeated service calls, disk writes, repeated info/warning log lines (log once per condition), repeated issue-registry create/delete, and entity state writes that change nothing.

## 4. Flows
- Repairs fix flow: Home Assistant starts it with `{"issue_id": ...}`. `async_step_init` only returns `await self.async_step_confirm()`. The form and the save live in `async_step_confirm`. Translations use `issues.<id>.fix_flow.step.confirm`.
- Every config, options, reconfigure and repair step handles its first input correctly and has translations, abort and error strings.
- Optional fields use `suggested_value`, not `default=`.
- Reconfigure uses `async_update_reload_and_abort` with unique_id checks.
- Options reload uses `OptionsFlowWithReload`. Do not add an update listener next to it.

## 5. Locations and entities
- Support zones other than `zone.home` (`in_zones`).
- Use `has_entity_name`, `translation_key`, stable unique_ids, device info, and `entity_category` for config and diagnostic entities.
- No `state_class` without a matching unit. Monetary totals use `total`. Mention removed state classes in the CHANGELOG (users get a statistics repair).
- Coordinators live on `entry.runtime_data`.
- Catch service failures as `HomeAssistantError`.

## 6. Versions, translations and tooling
- Minimum Home Assistant version is set in `hacs.json`. Tests pin `pytest-homeassistant-custom-component` to the matching HA release and treat deprecation warnings as errors.
- Guard APIs newer than the minimum at runtime (for example `config_entry_id` on repair issues).
- `translations/en.json` is the source. There is no `strings.json`. All 25 languages must have the same keys and placeholders. Write natural, idiomatic text that matches Home Assistant's own terminology per language, not literal translations.

## 7. Tests
- `tests/test_hacs_review_regressions.py` has one named test per review point. Add a test there for every new review point. Never remove one.
- Keep ruff, pytest, hassfest, HACS and translation validation green.

## 8. Release and review
- Bump `manifest.json`, add a dated CHANGELOG section, tag `vX.Y.Z`, and wait for a green GitHub Validate run on that commit.
- In the HACS PR, update only the three links and re-request review. No extra comments or pings.
- Credit reviewers in the README Credits section and the CHANGELOG, not in codeowners or Co-authored-by.
- Do not use GitLab Duo.
