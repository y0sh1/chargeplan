# Changelog

## Unreleased

### Changed

- Added a Credits section to the README. Thanks to [@frenck](https://github.com/frenck) for the review and suggestions in [hacs/default#17392](https://github.com/hacs/default/pull/17392).
- Rewrote the non-English translations so they read naturally for Home Assistant users. Keys and placeholders are unchanged.

## 0.2.0 - 2026-12-29

### Added

- Optional delayed top-off for battery care. When enabled and the calendar target is above the hold level, ChargePlan first charges to the hold level, then finishes the remaining charge shortly before departure. Defaults: hold 80%, ready before departure 30 minutes, minimum lead 45 minutes. Off by default. Top-off start is deadline minus the ready-before margin minus the taper-aware charge time, and never later than the minimum lead.
- Top-off and fail-safe time estimates account for slower charging near the top of the battery. Defaults: taper start 90% SoC, taper power factor 0.5.
- One-time Home Assistant Repairs notice after upgrading an existing config entry. The notice explains delayed top-off, can enable it and set the hold level, and can be ignored. New installs that just completed setup do not see it.
- Climate mode option for preconditioning. Default `turn_on` calls `climate.turn_on`. Other values: `auto`, `heat_cool`, `heat`, `cool`.
- README badges for the GitHub release, validation workflow, and HACS.

### Fixed

- Preconditioning starts a climate entity with the configured HVAC mode, sends the command once per window, catches service errors, and only turns off a switch or climate that ChargePlan started.
- Home detection looks up the configured zone and compares the tracker with the zone name, including custom zones.
- Charging current and phase mode are written only when the value differs from the current entity state.
- Optional config and options fields can be cleared. Forms use `suggested_value` instead of a sticky `default`.

### Changed

- `stop_manual_charging` is on by default, so chargers that start automatically when a car is plugged in are paused outside planned charging times.
- Preconditioning turns the charger on so cabin climate can run on wall power. When preconditioning is the only reason to charge, ChargePlan uses the charger minimum current, typically 6 A. The car charge limit must be above the current SoC, otherwise some cars refuse to draw power.
