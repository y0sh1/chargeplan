# Changelog

## Unreleased

### Added

- Optional delayed top-off for battery care. When enabled and the calendar target is above the hold level, ChargePlan first charges to the hold level, then finishes the remaining charge shortly before departure. Defaults: hold 80%, ready before departure 30 minutes, minimum lead 45 minutes. Off by default. Top-off start is deadline minus the ready-before margin minus the taper-aware charge time, and never later than the minimum lead.
- Top-off and fail-safe time estimates account for slower charging near the top of the battery. Defaults: taper start 90% SoC, taper power factor 0.5.
- One-time Home Assistant Repairs notice after upgrading an existing config entry. The notice explains delayed top-off, can enable it and set the hold level, and can be ignored. New installs that just completed setup do not see it.

### Changed

- Preconditioning turns the charger on so cabin climate can run on wall power. When preconditioning is the only reason to charge, ChargePlan uses the charger minimum current, typically 6 A. The car charge limit must be above the current SoC, otherwise some cars refuse to draw power.
