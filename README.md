# EV Charge Planner

Home Assistant HACS custom integration for smart EV charging based on calendar deadlines, dynamic electricity prices, and opt-in solar surplus.

> **Status:** Specification only. This README describes what will be built. Implementation starts after the specification is reviewed and approved. The implementation milestones in section 10 will become GitLab issues after that review.

## Table of contents

1. [Overview and goals](#1-overview-and-goals)
2. [Core features (v1 scope)](#2-core-features-v1-scope)
3. [Control logic and priority](#3-control-logic-and-priority)
4. [Home Assistant entities](#4-home-assistant-entities)
5. [Configuration (config flow and options flow)](#5-configuration-config-flow-and-options-flow)
6. [Architecture](#6-architecture)
7. [Repository structure and HACS compliance](#7-repository-structure-and-hacs-compliance)
8. [HACS distribution](#8-hacs-distribution)
9. [Testing and CI](#9-testing-and-ci)
10. [Roadmap and out of scope](#10-roadmap-and-out-of-scope)

---

## 1. Overview and goals

EV Charge Planner replaces proprietary smart-charging apps (for example Polestar Energy) inside Home Assistant. The user keeps full local control.

The user tells the planner, through a calendar, how full the car must be and by when. The planner then charges the car:

- with surplus solar power, if the user opts in, and/or
- in the cheapest time slots of a dynamic electricity contract (Zonneplan, Tibber, Nord Pool, ENTSO-e, or a custom price sensor).

The integration is generic. It works with any EV, any wallbox or charger, any dynamic tariff provider, and any Home Assistant calendar, as long as Home Assistant exposes the required entities.

Design goals:

- **Local first.** All logic runs in Home Assistant. No cloud account of this integration is required.
- **Vendor neutral.** Chargers, cars, price sources, and calendars are referenced by entity ID.
- **Safe by default.** The planner only controls a charger when the configured car is at home and connected. It never fights other cars on a shared charger.
- **Predictable.** The deadline target always wins over solar-only charging when the target would otherwise be missed.
- **Multiple cars.** One config entry per car. Several entries can share one charger.

---

## 2. Core features (v1 scope)

### 2.1 Calendar-driven charging targets

- The planner reads any Home Assistant `calendar.*` entity. Examples: a dedicated calendar (`calendar.ev_charging`), or a shared calendar (Proton, CalDAV, Google, or Local Calendar).
- An optional keyword or prefix filter selects the events for this car, for example `EV` or `Polestar`. With two cars on one calendar, each config entry uses its own keyword (for example `Car A` and `Car B`).
- The planner parses the target state of charge (SoC) from the event summary. If the summary has no percentage, it checks the event description.
  - Accepted formats include `EV 80%`, `Polestar 90%`, `80 %`, and `SoC 75%`.
  - The first percentage in the range 1–100 wins.
  - An event that matches the keyword but has no valid percentage is ignored. The planner logs a warning.
- **The event end time is the charging target deadline.** The car must reach the target SoC by the end time of the event, not by its start time.
- All-day events: the deadline is a configurable time on that day (default 08:00 local time).
- The planner looks ahead a configurable number of days (default 7) and uses the next matching event whose end time is still in the future.
- When no upcoming event exists, a configurable fallback applies:
  - `idle`: do not charge (default),
  - `minimum_soc`: charge to a fallback minimum SoC, using the cheapest slots or solar surplus,
  - `negative_price_only`: charge only when the price is zero or negative.
- The planner refreshes calendar data periodically (default every 15 minutes) and when the calendar entity changes.

### 2.2 Home location and connection detection

- The planner checks the EV `device_tracker.*` entity against a configurable zone (default `zone.home`).
  - The car is "at home" when the tracker state equals the zone name (for example `home`).
  - A `person.*` entity is also accepted if it reflects the car location.
- An optional connection sensor tells the planner that the car is physically connected to the charger:
  - a `binary_sensor.*` plugged-in sensor (`on` = connected), or
  - a charger status `sensor.*` with a configurable list of "connected" states.
- If no connection sensor is configured, the planner assumes the car is connected when it is at home. This is less safe and is documented in the config flow.
- The planner acts only when the car is at home **and** connected.
- **Built-in car charge timers:** many cars have their own charging schedule (for example a timer that only allows charging between 02:30 and 08:00). Such a timer blocks charging outside its window, so the planner cannot use cheap slots or solar surplus at other times. The user must disable the car timer. If an optional car timer entity is configured and is on, the planner raises a warning in the log and in the charging mode attributes.

### 2.3 Multi-car support on a shared charger

- The integration supports multiple config entries (`single_config_entry: false` in `manifest.json`).
- Each entry represents one EV and has its own Home Assistant device, entities, SoC sensor, battery capacity, location sensor, connection sensor, and calendar or keyword filter.
- **Passive-by-default rule:** an entry controls the charger only when **that** car is at home **and** connected. A car that is away or not connected never turns off a shared charger and never changes its current or phase setting.
- **Shared charger coordination:** the integration keeps a registry in `hass.data[DOMAIN]`, keyed by the charger switch entity ID.
  - The connected car claims the charger. The registry stores the owner entry ID.
  - When the owner car disconnects or leaves, it releases the claim. It stops charging only if it started the charging itself.
  - If sensor delay makes more than one car claim the same charger at the same time, the registry marks a conflict. All involved entries set their charging mode to `charger_conflict`, stop sending charger commands, and log a warning. The conflict clears when only one claim remains.
- Entries that use different charger switches do not interact.

### 2.4 Car charge limit handling (`number.*` / `sensor.*`)

The car itself can have a charge limit. The planner must respect it, and it must warn the user when the calendar asks for more than the car allows.

- Optional `car_charge_limit_entity`:
  - a writable `number.*` entity, for example a limit in steps of 10% (min, max, and step are read from the entity attributes), or
  - a read-only `sensor.*` entity.
- **Calendar target ≤ car limit:** the planner keeps the car limit unchanged. It stops charging through the charger when the car SoC reaches the exact calendar target.
- **Calendar target > car limit:**
  - If the entity is a writable `number.*` and auto-raise is enabled, the planner raises the car limit to the lowest valid step that is greater than or equal to the target. It respects the entity `step` and `max`. Example: target 95%, step 10% → car limit 100%. The planner then stops through the charger at the exact target SoC.
  - If the entity is a read-only `sensor.*`, auto-raise is disabled, the target is above `max`, or the service call fails, the planner:
    - turns on the `binary_sensor` charge limit warning, with the reason in an attribute,
    - writes a warning to the log,
    - caps the effective planning target at the current car limit, so it does not schedule slots that the car cannot use.
- Auto-raise is controlled by a switch entity (see section 4). The planner does not lower the car limit again automatically.
- If no car charge limit entity is configured, the calendar target is used as is.

### 2.5 Dynamic electricity price planning (pluggable adapters)

The planner reads prices through adapters. Each adapter converts the source data into a normalized list of price slots: `start`, `end`, `price_eur_per_kwh`.

| Adapter | Source | Notes |
| --- | --- | --- |
| Zonneplan | Zonneplan (`zonneplan_one`) price sensor | Reads the `forecast` attribute with 15-minute or 60-minute slots. Price in €/kWh = `price_tax_included.amount / 1e7`. |
| Tibber | Tibber price sensor | Reads hourly or quarter-hourly forecast attributes (`today` / `tomorrow` style lists, or the equivalent forecast attribute). |
| Nord Pool / ENTSO-e | Nord Pool or ENTSO-e price sensor | Reads `raw_today` / `raw_tomorrow`, or `prices_today` / `prices_tomorrow`. Supports hourly and quarter-hourly data. |
| Generic / custom | Any price sensor | The user configures the attribute name and the field names for start, end, and price, plus an optional price multiplier. |

Adapter selection is automatic when the source integration is recognized, or manual in the config flow.

Planning algorithm:

1. Determine the effective target SoC (calendar target, capped by the car limit if needed; see 2.4).
2. Calculate the energy needed:
   `energy_kwh = (target_soc - current_soc) / 100 * usable_battery_kwh / charging_efficiency`
3. Convert the energy to a charging duration with the configured charging power (or the power that follows from the configured max current and number of phases).
4. Convert the duration to the number of required price slots, rounded up.
5. Select the cheapest slots between now and the departure deadline. Slots can be non-contiguous.
6. If not enough time remains before the deadline, schedule all remaining slots and report that the target may not be reached.
7. Recalculate automatically when:
   - tomorrow's prices arrive,
   - the car SoC changes,
   - the calendar changes,
   - the user presses "Recalculate schedule now",
   - the planner is enabled or disabled.

During a planned slot, the planner turns the charger on. Outside planned slots, it turns the charger off, unless solar surplus or negative-price charging applies.

**Negative-price charging (optional):** a switch enables charging whenever the current price is ≤ 0 €/kWh, while the car is at home and connected, up to a configured cap or the car limit.

### 2.6 Solar surplus charging (opt-in)

- A `switch` entity enables solar surplus charging (opt-in, default off).
- **Available surplus** is calculated from the P1 net grid power plus the current EV charger power, so the calculation does not oscillate when the car is already charging:
  `surplus_w = (-P_grid) + P_ev`
  - `P_grid` is positive when importing and negative when exporting.
  - The P1 source can be one signed net power sensor, or separate import and export power sensors (`P_grid = P_import - P_export`).
- **Optional PV inverter power sensor (`P_pv`)** as an upper bound:
  `effective_surplus_w = min(surplus_w, P_pv)`
  This prevents charging from other sources that make the grid power negative.
- If `effective_surplus_w` is negative, there is no surplus. On a charger that supports phase switching, the planner can still charge on 1 phase when the surplus is above the 1-phase minimum.
- **Hysteresis** prevents relay chatter:
  - start threshold (W) and stop threshold (W),
  - minimum on duration and minimum off duration,
  - a smoothing window or moving average for the surplus value.
- **Dynamic charging current:** if the charger exposes a current limit `number.*` in amperes, the planner sets the current to match the surplus, within the entity min and max (for example 6–16 A).
  `current_a = floor(surplus_w / (phases * voltage))`, with voltage default 230 V.
- **Optional 1-phase / 3-phase switching:** if the charger exposes a phase mode control, the planner can switch phases:
  - 1 phase, 6–16 A ≈ 1.4–3.7 kW, for lower solar surplus,
  - 3 phases, 6–16 A ≈ 4.1–11 kW, for high surplus or for dynamic-price slots.
  - A phase-switch cooldown prevents frequent switching.
- **Priority:** the dynamic deadline plan takes priority over solar-only mode when solar charging alone cannot meet the calendar target on time. See section 3.
- Home battery coordination is **not** part of v1 (see section 10).

---

## 3. Control logic and priority

The coordinator evaluates the state on every relevant state change and at least once per minute. It applies these rules in order:

1. **Planner disabled** → the planner sends no charger commands. Mode: `idle`.
2. **Charger conflict** → no charger commands. Mode: `charger_conflict`.
3. **Car not at home** → passive, no charger commands. Mode: `away`.
4. **Car not connected** → passive, no charger commands. Mode: `unplugged`.
5. **Target reached** (SoC ≥ effective target) → stop charging if this entry started it. Mode: `target_reached`.
6. **Deadline plan requires charging now** → charge at the configured max current (3 phases if available). Mode: `dynamic_planned`.
7. **Negative-price charging enabled and price ≤ 0** → charge. Mode: `negative_price`.
8. **Solar surplus enabled and surplus above the start threshold** → charge with surplus-matched current and phases. Mode: `solar_surplus`.
9. **Otherwise** → stop charging if this entry started it. Mode: `idle`.

Deadline feasibility check: before the deadline, the planner estimates whether the remaining solar and planned slots are enough. If the target is at risk, it adds the cheapest remaining slots, and rule 6 applies during those slots.

The planner only stops charging that it started itself, or charging while it owns the charger. It does not stop charging that the user started manually, unless the user enables that option.

On unload or Home Assistant shutdown, the planner releases its charger claim. It does not change the charger state during shutdown.

---

## 4. Home Assistant entities

All entities are created per EV config entry and grouped under one device per car.

### `switch`

| Entity | Default | Purpose |
| --- | --- | --- |
| Planner enabled | on | Master switch for this car. |
| Solar surplus enabled | off | Opt-in for solar surplus charging. |
| Negative-price charging enabled | off | Charge when price ≤ 0 €/kWh. |
| Auto-raise car charge limit enabled | off | Allow raising a writable car charge limit. |

### `sensor`

| Entity | Values / unit | Purpose |
| --- | --- | --- |
| Charging mode | `idle`, `away`, `unplugged`, `dynamic_planned`, `solar_surplus`, `negative_price`, `target_reached`, `charger_conflict` | Current planner state. Attributes include warnings, such as an active car charge timer. |
| Next departure deadline | timestamp | End time of the next matching calendar event (the charging target deadline). |
| Target SoC | % | Effective target for the current plan. |
| Planned schedule | number of planned slots | Attribute `slots`: list of planned slots with start, end, and price. |
| Estimated session cost | € | Estimated cost of the planned slots. |
| Available solar surplus | W | Current effective surplus. |

### `binary_sensor`

| Entity | Purpose |
| --- | --- |
| Charge limit warning | On when the calendar target exceeds the car limit and the planner cannot raise it. Attribute `reason`. |
| Car home and plugged in | On when this car is at home and connected. |

### `number`

| Entity | Purpose |
| --- | --- |
| Fallback minimum SoC | Minimum SoC for the `minimum_soc` fallback. |
| Max charging current | Upper current limit (A) that the planner may use. |

### `button`

| Entity | Purpose |
| --- | --- |
| Recalculate schedule now | Forces a new plan. |

---

## 5. Configuration (config flow and options flow)

The config flow creates one entry per car. The options flow allows changing all settings later.

1. **EV and location**
   - Car name
   - SoC sensor (`sensor.*`, %)
   - Usable battery capacity (kWh)
   - Location entity (`device_tracker.*` or `person.*`)
   - Home zone (default `zone.home`)
   - Optional connection sensor (`binary_sensor.*` or charger status `sensor.*`, with connected states)
   - Optional car charge limit entity (`number.*` or `sensor.*`)
   - Optional car charge timer entity
2. **Charger and phase control**
   - Charger switch (`switch.*`)
   - Optional charger power sensor (W or kW)
   - Optional charging current `number.*` (A), with min and max
   - Number of phases and voltage
   - Charging efficiency (default 0.90)
   - Optional phase mode control entity and its 1-phase / 3-phase values
3. **Dynamic prices**
   - Price sensor
   - Adapter (automatic, Zonneplan, Tibber, Nord Pool / ENTSO-e, generic)
   - Generic adapter fields, if selected
   - Negative-price cap SoC
4. **Calendar and defaults**
   - Calendar entity (`calendar.*`)
   - Optional keyword filter
   - Look-ahead days
   - All-day event deadline time
   - Fallback behavior (idle, minimum SoC, negative price only)
   - Fallback minimum SoC
5. **Solar surplus**
   - P1 net power sensor, or separate import and export sensors
   - Optional PV inverter power sensor
   - Start and stop thresholds
   - Minimum on and off durations
   - Phase-switch cooldown

The config flow validates that selected entities exist and have the expected domain. It prevents duplicate entries for the same car (same SoC sensor and charger).

---

## 6. Architecture

- **`__init__.py`**: sets up and unloads config entries, forwards platforms, and owns the shared charger registry in `hass.data[DOMAIN]`.
- **`coordinator.py`**: `DataUpdateCoordinator` per entry. Subscribes to state changes of the configured entities, runs the control logic in section 3, and publishes the result to the entities.
- **`calendar_parser.py`**: reads calendar events through the `calendar.get_events` service, applies the keyword filter, and parses the target SoC and deadline.
- **`planner.py`**: pure planning logic. Calculates energy and slots, selects the cheapest slots, and checks deadline feasibility. No Home Assistant calls, so it is easy to unit test.
- **`price_adapters/`**: one module per price source plus a base class and a normalized slot type.
- **`solar.py`**: surplus calculation, PV upper bound, hysteresis, current calculation, and phase selection.
- **`charger_controller.py`**: sends charger commands (switch, current, phases), tracks whether this entry started the charging, and coordinates with the shared charger registry.
- **Car charge limit logic**: lives in the coordinator with a small helper that computes the next valid step.
- **`diagnostics.py`**: diagnostics download with configuration and planner state. Entity IDs are allowed; no secrets are stored by this integration.

All I/O uses Home Assistant async APIs. The planner does not call external cloud APIs directly; it reads Home Assistant entities that other integrations provide.

---

## 7. Repository structure and HACS compliance

```text
ev-charge-planner/
├── custom_components/
│   └── ev_charge_planner/
│       ├── __init__.py
│       ├── manifest.json
│       ├── const.py
│       ├── config_flow.py
│       ├── coordinator.py
│       ├── planner.py
│       ├── solar.py
│       ├── calendar_parser.py
│       ├── charger_controller.py
│       ├── diagnostics.py
│       ├── sensor.py
│       ├── switch.py
│       ├── binary_sensor.py
│       ├── number.py
│       ├── button.py
│       ├── price_adapters/
│       │   ├── __init__.py
│       │   ├── base.py
│       │   ├── zonneplan.py
│       │   ├── tibber.py
│       │   ├── nordpool.py
│       │   └── generic.py
│       └── translations/
│           ├── en.json
│           └── nl.json
├── tests/
├── .gitlab-ci.yml
├── hacs.json
├── README.md
└── LICENSE
```

HACS requirements:

- `hacs.json` with `name` and a minimum Home Assistant version.
- `manifest.json` with `domain`, `name`, `version` (semver), `codeowners`, `documentation`, `issue_tracker`, `config_flow: true`, `iot_class: local_polling`, and `single_config_entry: false`, so multiple config entries (one per car) are allowed.
- Translations for English and Dutch.
- Versioned releases with semantic versioning.

---

## 8. HACS distribution

HACS installs custom integrations from GitHub repositories. It cannot install directly from GitLab.

Options:

1. **GitHub mirror (recommended for HACS users):** keep the source on GitLab and mirror it to a GitHub repository. HACS then installs from the GitHub mirror. Releases are created on both sides.
2. **Manual or CI deployment from GitLab:** copy `custom_components/ev_charge_planner/` into the Home Assistant `config/custom_components/` directory, manually or with a GitLab CI deployment job, and restart Home Assistant.

The choice is open. It does not block development.

---

## 9. Testing and CI

- Tests use `pytest` and `pytest-homeassistant-custom-component`.
- Unit tests cover:
  - the planner algorithm (energy, slot count, cheapest slot selection, deadline feasibility),
  - each price adapter, including Zonneplan `forecast` scaling by `1e7`,
  - the calendar parser (keyword filter, percentage formats, all-day events),
  - solar surplus calculation, PV upper bound, hysteresis, current and phase selection,
  - home and connection detection,
  - car charge limit handling (keep, raise to step, warning and cap),
  - shared charger coordination and `charger_conflict`,
  - config flow and options flow.
- `.gitlab-ci.yml` runs linting, tests, and HACS / hassfest validation.

---

## 10. Roadmap and out of scope

### Out of scope for v1

- **Home battery coordination** (home battery power or SoC). Intentionally deferred. A later version can subtract home battery discharge from the surplus, so the car does not charge from the home battery.
- **Lovelace custom frontend card** for the charging schedule. Planned as phase 2.

### Implementation milestones

These milestones will become GitLab issues after the specification is reviewed.

1. Project scaffolding: HACS structure, `manifest.json`, `hacs.json`, translations, GitLab CI, test setup.
2. Config flow and options flow with the five configuration steps.
3. Calendar parser: event selection, keyword filter, target SoC, deadline.
4. Price adapters: base model, Zonneplan, Tibber, Nord Pool / ENTSO-e, generic.
5. Planner algorithm: energy, slots, cheapest selection, recalculation triggers.
6. Home location, connection detection, and car timer warning.
7. Car charge limit handling and warning.
8. Charger controller and shared charger coordination for multiple cars.
9. Solar surplus charging: surplus calculation, hysteresis, current control, phase switching.
10. Entities: switches, sensors, binary sensors, numbers, button.
11. Diagnostics, documentation, and first release.
12. Phase 2: Lovelace card.
