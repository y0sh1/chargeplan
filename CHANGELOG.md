# Changelog

## 0.2.5 - 2027-01-01

### Fixed

- Diagnostics redact the car charge-timer entity and the preconditioning keyword.
- A person or tracker whose `in_zones` attribute contains the configured home zone counts as home, even when the state string is `not_home`.
- Unavailable, unknown, or missing source states are not treated as unplug, off, or a manual override. The control loop keeps running so fail-safe, stop, and charger release still happen.
- Config switches and numbers stay available during a source outage, and restore ignores an unavailable last state.
- Preconditioning stop waits for a real `off`. Ownership is dropped on a manual override and cleared only after a confirmed off.
- The car charge limit is raised once per cycle to the final target, and only while the planner may command the car.
- Failed charger stops are retried. Current and phase trackers survive reload and stay bound to the entity id.
- Removing a ChargePlan entry stops a charger that ChargePlan started and restores the original current.
- Nord Pool and Tibber keep a zero price slot and scale Nord Pool prices by unit.
- A failing calendar backs off instead of being called every cycle. An all-day deadline is refreshed when it passes. Planner remaining time uses UTC.
- Config and options flows validate only the current step, reject out-of-range numbers, and allow every optional field to be cleared.
- Source readings use one freshness model with expiry. A restart or a short dropout no longer stops charging or undoes a user stop. After start or reload, ChargePlan waits until required sources have been read once, except for a real fail-safe.
- A stale P1 reading expires after a few minutes, and a stale SoC is bounded by energy delivered since the last reading.
- Charger release and entry removal use the same bounded confirm-and-retry. The shared charger claim is released, and the original current is restored even if the stop is not confirmed.
- The car charge limit is not raised again after the user lowers it, and delayed top-off keeps the hold limit until the top-off window starts.
- Calendar failures, an unavailable calendar, and a passed deadline back off. Only the recalculate button skips that backoff.
- Solar current changes use a delayed store save. Ownership and override changes still save immediately.
- Optional entity fields use an entity picker. Clearing a field omits it.
- Fallback minimum SoC and Boost target keep the value set on the number entity across reload. An options change still wins when that option itself changed.
- The charging mode and schedule warning stay visible during a price outage fail-safe. A source outage is logged once, and recovery is logged once.
- An entry stored with charging efficiency 90 is migrated to 0.90.
- A failed options form keeps the values the user just entered.
- An expired location or plug sensor no longer leaves a charger ChargePlan started running past the target.
- A stale SoC is estimated only from a trustworthy power reading, capped at the configured maximum. The stale session also stops at the planned energy plus a small margin. A missing or zero power reading does not declare the target reached.
- Removing an entry retries a slow charger stop up to the confirm bound, then restores the original current.
- A stale SoC session is not ended from elapsed time at maximum power. Without a trustworthy power reading, charging continues until a fresh SoC arrives. With a trustworthy reading, the planned-energy cap uses measured energy.
- A fresh unplug or not-home reading releases the charger even when the other presence source has expired.
- Entry removal keeps the charger claim until the stop is confirmed or the retry bound is exhausted.
- ChargePlan no longer turns preconditioning off when its window or the departure time ends. The car's own climate timer finishes the session. If the climate or switch ChargePlan started is still on after 35 minutes, ChargePlan turns it off. That fail-safe time is configurable from 10 to 120 minutes.
- A power reading is used for a stale SoC estimate only when it is plausible while charging. A 500 W under-read or a reading above the configured maximum is treated as missing, and charging continues until a fresh SoC arrives.
- Each calendar event starts its own preconditioning window. If climate is still on from the previous event, the fail-safe timer restarts for the new event.

### Changed

- Optional config-flow fields use `suggested_value` instead of `default=`. When an optional field is omitted, ChargePlan uses the documented runtime default.

## 0.2.4 - 2027-01-01

### Fixed

- Auto-raise of the car charge limit works for every new calendar event. A confirmed raise no longer leaves the tracker in a state that treats the next event as a manual override.
- Boost starts charging after a manual charger stop in the same planned slot, and after three unconfirmed start commands.
- A climate or switch that was already on when the preconditioning window started stays off if someone turns it off. ChargePlan sent nothing in that case, so the window is handled and no start command goes out.

### Changed

- Command confirmation trackers are per intent. Intent identity is the target entity, the requested value, and the reason. A new value, calendar event, Boost change, plug-in, arrival home, or entity change starts a fresh tracker.
- Tracker identity is stored with confirmation state. After a restart, a stored override is kept only when the identity still matches the current intent.
- ChargePlan entities become unavailable when a required source entity is missing, unknown, or unavailable, and become available again when that source returns.
- Estimated session cost now uses the currency of the price sensor, or the Home Assistant currency when the price sensor has no currency. The unit is no longer fixed to EUR. Home Assistant may ask to repair long-term statistics for that sensor if the unit changes.
- Diagnostics redact the entry title, car name, location, home zone, calendar, entity ids, calendar summary, and coordinates.
- Removing a ChargePlan entry deletes that entry's charger, charge-limit, and preconditioning storage.
- When ChargePlan releases a charger because the car left or unplugged, or because the entry was removed, it restores the charger current and phase mode it found before its first change, unless those values are unknown or were changed afterwards. A reload does not restore them. A raised car charge limit is still not lowered.

## 0.2.3 - 2027-01-01

### Fixed

- `stop_manual_charging` regression from 0.2.2. With the option on, ChargePlan again stops charging it does not want, including a charger auto-start right after plug-in and a charger that turns itself on while ChargePlan wants it off. Each unwanted start is stopped once, with the bounded confirm-and-retry. Plug-in, arriving home, or a change of the desired charger state starts a new charger intent. A manual charger start is respected only when `stop_manual_charging` is off. Climate and other manual-override rules are unchanged.

## 0.2.2 - 2026-12-31

### Added

- Advanced option **Command confirmation time** (default 10 minutes, range 2-30). ChargePlan waits this long for a slow cloud entity to report the requested state before a bounded retry.

### Fixed

- Commands are sent once per window or intent. If the entity never reports the requested state, ChargePlan retries at most twice, spaced by the confirmation time, then warns. This is intentional: cars such as a Polestar on a cloud API can take about 5 minutes to poll, so a retry is needed, but a command on every coordinator cycle is not.
- If the entity was seen in the requested state and later changes away, ChargePlan treats that as a manual override and does not send the command again for that window or intent.
- A moved calendar event only updates the stored window end.
- Preconditioning and charger ownership are written to disk only when a stored value changes. Idle cycles no longer rewrite the storage files.
- Repeated calendar, preconditioning, charger, and charge-limit warnings are logged once until the condition changes.

## 0.2.1 - 2026-12-30

### Added

- Reconfigure flow so an existing car can change its setup without being removed. The flow updates the unique ID, aborts when that car and charger are already used, and finishes with `reconfigure_successful`.

### Changed

- Added a Credits section to the README. Thanks to [@frenck](https://github.com/frenck) for the review and suggestions in [hacs/default#17392](https://github.com/hacs/default/pull/17392).
- Rewrote the non-English translations so they read naturally for Home Assistant users. Keys and placeholders are unchanged.
- Minimum Home Assistant version is 2026.10.0. Tests run with `pytest-homeassistant-custom-component` 0.13.375 against Home Assistant 2026.10.4. Repair issues pass `config_entry_id` on Home Assistant 2026.11 and later, where that API exists. Options changes reload through `OptionsFlowWithReload`. `strings.json` is not shipped: custom integrations load `translations/en.json`, and Home Assistant does not compile `strings.json` for them.

### Fixed

- The delayed top-off Repairs fix flow now shows its form. Home Assistant starts a repair flow with `{"issue_id": ...}`, so the first step only opens the confirm form. Saving happens after submit, `issue_id` is not stored in options, and the notice stays until the user submits.
- Preconditioning remembers that ChargePlan started the climate, switch, or button. If the calendar event moves during an active window, or Home Assistant restarts, ChargePlan still turns off only what it started.
- The delayed top-off upgrade notice is persistent, so it stays visible across a restart until it is fixed or ignored.
- Charger ownership is restored after a restart, so ChargePlan can stop charging it started when **Allow the planner to stop charging that was started manually** is off.
- The planned schedule sensor no longer uses a measurement state class without a unit.
- Service call failures are caught as Home Assistant errors so a missing service cannot take the planner down.
- Changing the preconditioning entity stops the entity ChargePlan previously started.
- The estimated session cost sensor uses the monetary `total` state class.
- Removing a config entry deletes its delayed top-off repair notice.
- Options changes that swap the SoC sensor or charger update the config entry unique ID.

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
