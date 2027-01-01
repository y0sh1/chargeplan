<div align="center">

<img src="custom_components/chargeplan/brand/icon.png" width="120" alt="ChargePlan">

# ChargePlan

**Charge your EV automatically during the cheapest dynamic-tariff quarters and on solar surplus — driven by a simple calendar event.**

Local Home Assistant control for any car, charger, calendar, and price sensor.

<p align="center">
  <a href="https://github.com/y0sh1/chargeplan/releases"><img src="https://img.shields.io/github/v/release/y0sh1/chargeplan" alt="GitHub Release"></a>
  <a href="https://github.com/y0sh1/chargeplan/actions/workflows/validate.yml"><img src="https://github.com/y0sh1/chargeplan/actions/workflows/validate.yml/badge.svg" alt="Validate"></a>
  <a href="https://hacs.xyz/"><img src="https://img.shields.io/badge/HACS-Custom-41BDF5.svg" alt="HACS Custom"></a>
</p>

<p align="center">
  <a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=y0sh1&amp;repository=chargeplan&amp;category=integration"><img src="https://my.home-assistant.io/badges/hacs_repository.svg" alt="Open your Home Assistant instance and open a repository inside the Home Assistant Community Store."></a>
</p>

</div>

- **Calendar-driven target SoC.** Put the percentage in the event title. The event **end time** is the departure deadline.
- **Dynamic tariffs.** Zonneplan, Tibber, Nord Pool, or a generic sensor. The planner picks the cheapest 15-minute or 60-minute slots, even when they are not contiguous, and can plan provisionally on the prices that are already available.
- **Opt-in solar surplus.** Uses P1 grid power, an optional PV inverter cap, and 1-phase / 3-phase support when the charger allows it.
- **Multi-car and shared charger lock.** One config entry per car. A shared charger is claimed by the car that is home and plugged in.
- **Car charge-limit guard.** Respects the car’s own limit, can raise a writable limit, and warns when the calendar asks for more than the car allows.
- **Preconditioning on wall power.** Warm the cabin before departure. When ChargePlan starts preconditioning, it turns the charger on so climate can draw from the grid. If preconditioning is the only reason to charge, it uses the charger minimum current, typically 6 A. The car charge limit must be above the current SoC, otherwise some cars refuse to draw power.
- **Boost and fail-safe.** Charge now on demand, and charge immediately if the target would otherwise be missed.
- **Optional delayed top-off.** Hold at a lower SoC, for example 80%, and finish a higher calendar target such as 100% shortly before departure. Useful for NMC batteries that age faster at a high SoC. Off by default.

![How ChargePlan works](docs/images/how-it-works.svg)

![Example dynamic price schedule](docs/images/schedule-example.svg)

## What's new

Version 0.2.5 redacts the car charge-timer entity and preconditioning keyword in diagnostics, treats `in_zones` as home, and uses `suggested_value` for the remaining optional config-flow fields.

Version 0.2.4 starts a fresh command tracker whenever the intent changes. Auto-raise of the car charge limit works for every new calendar event, Boost starts charging after a manual stop or unconfirmed starts, and a climate or switch that was already on is not turned back on after someone turns it off. ChargePlan entities become unavailable when a required source entity cannot be read. The Bronze and Silver quality-scale rules that apply to this integration are met. Gold is not claimed.

Version 0.2.3 restores **Stop manual charging**: with that option on, ChargePlan stops charger auto-start after plug-in and any charging it does not want, once per unwanted start.

Version 0.2.2 sends each command once per window or intent, waits a confirmation time for slow cloud cars, retries at most twice, never overrides a manual change, and writes ownership to disk only when a stored value changes.

Version 0.2.1 fixes the delayed top-off Repairs form, keeps preconditioning ownership when the calendar event moves or Home Assistant restarts, and requires Home Assistant 2026.10.0 or newer.

Version 0.2.0 includes:

- **Delayed top-off** is available as an opt-in feature. After upgrading an existing car, Home Assistant shows a one-time Repairs notice so you can enable it or ignore it. New installs that just finished setup do not see that notice. Top-off timing accounts for slower charging near the top of the battery and finishes a configurable number of minutes before departure.
- **Preconditioning** keeps the charger on so climate can run on wall power, using minimum current when that is the only reason to charge. Climate entities start with a configurable mode, defaulting to `climate.turn_on`.
- **Stop manual charging** is on by default, so chargers that start automatically when a car is plugged in are paused outside planned charging times.
- Home detection works with custom zones, charger current and phase commands are sent only when the value changes, and optional settings can be cleared in the options flow.

See [CHANGELOG.md](CHANGELOG.md) for the release notes.

## Installation

ChargePlan is **not** in the HACS default store yet. Do not search for it in HACS until it is listed.

### Until ChargePlan is listed in HACS

1. In HACS, add [https://github.com/y0sh1/chargeplan](https://github.com/y0sh1/chargeplan) as a custom repository of type Integration, then install ChargePlan.
2. Or copy `custom_components/chargeplan/` into `config/custom_components/` and restart Home Assistant.

### After ChargePlan is listed in HACS

1. Open HACS and search for **ChargePlan**.
2. Install ChargePlan and restart Home Assistant.

Then add the integration in **Settings → Devices & services → Add integration → ChargePlan**. Create one entry per car. Add a calendar event such as `Polestar 80%`. The event end time is the departure deadline.

Disable the car’s built-in charge timer. If that timer is on, the planner cannot use cheap slots or solar surplus outside the timer window.

If no connection sensor is configured, the planner assumes the car is connected whenever it is at home.

## Calendar examples

| Event | What the planner does |
| --- | --- |
| Timed event `Polestar 80%`, ends 08:00 | Target 80% SoC. The car must reach that target by **08:00**, the event end time. |
| All-day event `EV 90%` | Target 90% SoC. The deadline is the configured all-day time, default **08:00**. |
| Keyword filter `Polestar` | Only events whose summary or description contains `Polestar` are used for this car. |
| Preconditioning keyword `precondition` | If set, preconditioning runs only for matching events that also contain that keyword. |

Accepted SoC formats include `EV 80%`, `Polestar 90%`, `80 %`, and `SoC 75%`. The first percentage from 1 to 100 wins. The planner checks the summary first, then the description. An event that matches the keyword but has no valid percentage is ignored.

When no upcoming event exists, the fallback is `idle` (default), `minimum_soc`, or `negative_price_only`.

## Delayed top-off

Delayed top-off is optional battery care for cars that should not sit at a high SoC for hours. It is **off by default**. Existing charging behaviour stays the same until **Delayed top-off enabled** is turned on.

Configure it in the config flow or later under **Settings → Devices & services → ChargePlan → Configure → Delayed top-off**:

| Option | Default | Purpose |
| --- | --- | --- |
| Delayed top-off enabled | off | Runtime switch. Turns the hold and late top-off strategy on or off. |
| Hold level | 80% | SoC ChargePlan reaches first when the calendar target is higher. |
| Ready before departure | 30 minutes | How many minutes before the event end time the top-off should be finished. Range 0–120. Default 30. |
| Minimum top-off lead time | 45 minutes | Latest start of the top-off window before the event end time. The window starts earlier when the remaining charge needs more time. |
| Taper start SoC | 90% | Above this SoC the time estimate uses reduced effective charging power. |
| Taper power factor | 0.5 | Fraction of full charging power assumed above the taper start SoC. |

**Example:** calendar event `Polestar 100%`, hold level 80%. ChargePlan first charges to 80% in the cheapest slots or on solar surplus, then waits in mode `holding`. Shortly before the event end time it enters mode `top_off` and charges from 80% to 100%, preferring the cheapest known slots in that window. If 100% would otherwise be missed, fail-safe starts earlier and still aims at 100%. A target of 80% or lower is unchanged.

The top-off start is `deadline − ready-before margin − estimated taper-aware charge time`, and never later than the minimum lead. If preconditioning is enabled, the start is also no later than the preconditioning lead time. Estimated charge time uses usable battery capacity, charging efficiency, and full power `phases × voltage × max current` up to the taper start SoC. Above that SoC it uses full power times the taper factor, default 0.5 from 90%. The same taper estimate is used for the fail-safe duration check. ChargePlan does not read a car time-to-full sensor.

The charging mode sensor shows `holding` or `top_off`, plus attributes `hold_soc` and `top_off_start`. If preconditioning is also enabled, the top-off window starts no later than the preconditioning lead time so cabin climate can overlap with wall-power charging. Boost ignores the hold level. If auto-raise is on, the car charge limit is raised to the calendar target when top-off, fail-safe, or boost starts.

After an upgrade, each existing config entry gets one Repairs notice, **Delayed top-off is available**. The fix flow can enable the feature and set the hold level. The notice can be ignored. ChargePlan stores `last_notified_feature` on the entry so the notice is not shown again. Brand-new entries created by the config flow already store that marker, so they skip the notice.

## Supported and tested devices

These combinations are covered by the ChargePlan test setup and the hardware named below. Other cars, chargers, calendars, and price sensors should work when they expose the standard Home Assistant entities ChargePlan uses, but they are untested.

| Command | Tested with |
| --- | --- |
| Charger switch, current, and phases | Zaptec charger via the Zaptec integration |
| Car SoC, location, connection, and charge limit | Polestar 2 via the Polestar integration |
| Price slots | Zonneplan price sensor via the Zonneplan adapter |
| Departure deadline | Home Assistant `calendar` entity |

## Supported price providers

| Adapter | Source | Notes |
| --- | --- | --- |
| Zonneplan | Zonneplan (`zonneplan_one`) price sensor | Reads the `forecast` attribute with 15-minute or 60-minute slots. Price in €/kWh is `price_tax_included.amount / 1e7`, or a euro price when the magnitude is already small. |
| Tibber | Tibber price sensor | Reads hourly or quarter-hourly `forecast`, `today` / `tomorrow`, or nested `price_info` lists. |
| Nord Pool / ENTSO-e | Nord Pool or ENTSO-e price sensor | Reads `raw_today` / `raw_tomorrow`, or `prices_today` / `prices_tomorrow`. Supports hourly and quarter-hourly data. |
| Generic | Any price sensor | Configure the attribute name and the start, end, and price fields, plus an optional price multiplier. |
| Automatic | Detected from the sensor | Default adapter selection in the config flow. |

## Details

Open a section for the full reference. The planner stays local: it reads Home Assistant entities and does not call price-provider clouds itself.

<details>
<summary><strong>Full entity reference</strong></summary>

All entities are created per EV config entry and grouped under one device per car. Unique IDs are `{entry_id}_{key}`.

### Switches

| Entity | Default | Purpose |
| --- | --- | --- |
| Planner enabled | on | Master switch for this car. |
| Solar surplus enabled | off | Opt-in for solar surplus charging. |
| Negative-price charging enabled | off | Charge when price ≤ 0 €/kWh. |
| Auto-raise car charge limit enabled | off | Allow raising a writable car charge limit. |
| Preconditioning enabled | off | Opt-in for preconditioning before departure. |
| Delayed top-off enabled | off | Opt-in battery care: charge to the hold level first, then top off shortly before departure. |
| Boost / Charge now | off | Charge immediately at full configured power. Turns off automatically when the car is unplugged or reaches the boost target. Boost is not restored after a restart. |

### Sensors

| Entity | Values / unit | Purpose |
| --- | --- | --- |
| Charging mode | `idle`, `away`, `unplugged`, `dynamic_planned`, `solar_surplus`, `negative_price`, `target_reached`, `charger_conflict`, `boost`, `failsafe`, `preconditioning`, `holding`, `top_off` | Current planner state. Attributes include `warnings`, `car_charge_timer_active`, `preconditioning: true` when preconditioning runs alongside charging, and `hold_soc` plus `top_off_start` while delayed top-off is active. |
| Next departure deadline | timestamp | End time of the next matching calendar event. Attribute `summary` holds the event title. |
| Target SoC | % | Effective target for the current plan. |
| Planned schedule | number of planned slots | Attribute `slots`: list of planned slots with start, end, and price. |
| Estimated session cost | currency of the price sensor, otherwise the Home Assistant currency | Estimated cost of the planned slots. |
| Available solar surplus | W | Current effective surplus. |

### Binary sensors

| Entity | Purpose |
| --- | --- |
| Charge limit warning | On when the calendar target exceeds the car limit and the planner cannot raise it. Attribute `reason`: `read_only`, `auto_raise_disabled`, `above_max`, or `service_failed`. |
| Car home and plugged in | On when this car is at home and connected. |
| Schedule warning | On while the fail-safe is active. Attribute `reason`: `insufficient_time` or `missing_prices`. |

### Numbers

| Entity | Range | Purpose |
| --- | --- | --- |
| Fallback minimum SoC | 1–100% | Minimum SoC for the `minimum_soc` fallback. |
| Max charging current | 6–32 A | Upper current limit that the planner may use. |
| Boost target SoC | 1–100% | Target SoC for boost charging. |

### Button

| Entity | Purpose |
| --- | --- |
| Recalculate schedule now | Forces a new calendar read and a new plan. |

</details>

<details>
<summary><strong>Configuration and options reference</strong></summary>

The config flow creates one entry per car. The options flow can change every setting later. Empty optional entity fields are stored as unset.

The flow validates that selected entities exist and have the expected domain. It prevents duplicate entries for the same car and charger (same SoC sensor and charger switch).

### 1. EV and location

| Field | Required | Notes |
| --- | --- | --- |
| Car name | yes | Device name in Home Assistant. |
| State of charge sensor | yes | `sensor.*`, percent. |
| Usable battery capacity (kWh) | yes | Default 60. |
| Location entity | yes | `device_tracker.*` or `person.*`. |
| Home zone | yes | Default `zone.home`. The car is home when the tracker state equals the zone name, including a custom zone such as `zone.werkplaats`. |
| Connection sensor | no | `binary_sensor.*` (`on` = connected) or charger status `sensor.*`. |
| Connected states | no | Default `connected,charging,waiting` for a status sensor. |
| Car charge limit entity | no | Writable `number.*` or read-only `sensor.*`. |
| Car charge timer entity | no | `switch.*`, `binary_sensor.*`, or `input_boolean.*`. Warns when on. |

### 2. Charger and phase control

| Field | Required | Notes |
| --- | --- | --- |
| Charger switch | yes | `switch.*`. |
| Charger power sensor | no | W or kW. Used for solar surplus so charging does not oscillate. It is not used to estimate SoC. |
| Charging current entity | no | `number.*` in amperes. Min and max are read from the entity. |
| Number of phases | yes | `1` or `3`. Default 3. |
| Voltage (V) | yes | Default 230. |
| Charging efficiency | yes | Default 0.90. |
| Phase mode control entity | no | `select.*`, `number.*`, `switch.*`, or `sensor.*`. |
| 1-phase value / 3-phase value | no | Defaults `1` and `3`. |
| Allow the planner to stop charging that was started manually | no | Default on. Pauses chargers that start automatically when plugged in, such as Zaptec Go or Easee, outside planned charging slots. **Boost / Charge now** overrides this to charge immediately. |
| Command confirmation time (minutes) | no | Default 10, range 2-30. How long ChargePlan waits for a car, charger, climate, or charge-limit entity to report the requested state before a bounded retry. Use a value longer than the car's cloud poll interval. |

### 3. Dynamic prices

| Field | Required | Notes |
| --- | --- | --- |
| Price sensor | yes | `sensor.*`. |
| Price adapter | yes | `automatic`, `zonneplan`, `tibber`, `nordpool`, or `generic`. |
| Generic attribute / start / end / price fields | no | Used by the generic adapter. Defaults: `forecast`, `start`, `end`, `price`. |
| Generic price multiplier | no | Default 1.0. |
| Negative-price cap SoC (%) | yes | Default 100. |
| Fail-safe safety window for missing prices (hours) | yes | Default 6. |
| Boost target SoC | no | Default: effective target SoC, else car charge limit, else 100%. |

### 4. Calendar and defaults

| Field | Required | Notes |
| --- | --- | --- |
| Calendar entity | yes | `calendar.*`. |
| Keyword filter | no | Case-insensitive match in summary or description. |
| Look-ahead days | yes | Default 7. |
| All-day event deadline time | yes | Default `08:00:00`. |
| Fallback when no event exists | yes | `idle`, `minimum_soc`, or `negative_price_only`. Default `idle`. |
| Fallback minimum SoC (%) | yes | Default 50. |
| Calendar refresh interval (minutes) | yes | Default 15. The calendar is also refreshed when the calendar entity changes. |

### 5. Solar surplus

| Field | Required | Notes |
| --- | --- | --- |
| P1 net power sensor | no | Signed net power: positive import, negative export. |
| P1 import / export power sensors | no | Used when no net sensor is set. `P_grid = P_import - P_export`. |
| PV inverter power sensor | no | Upper bound on surplus. |
| Start threshold (W) | yes | Default 1400. |
| Stop threshold (W) | yes | Default 1200. |
| Minimum on / off duration (seconds) | yes | Default 60 / 60. |
| Surplus smoothing samples | yes | Default 3. |
| Phase-switch cooldown (seconds) | yes | Default 300. |

Solar charging stays off until **Solar surplus enabled** is turned on.

### 6. Preconditioning

| Field | Required | Notes |
| --- | --- | --- |
| Preconditioning entity | no | `switch.*`, `climate.*`, or `button.*`. |
| Lead time before event end (minutes) | yes | Default 20. Preconditioning may start this many minutes before the calendar event end time. |
| Stop preconditioning after (minutes) | yes | Default 35, range 10–120. If ChargePlan started the climate or switch and it is still on after this many minutes, ChargePlan turns it off. |
| Climate mode | yes | Default `turn_on`, which calls `climate.turn_on`. Other values: `auto`, `heat_cool`, `heat`, `cool`. Used only when the climate entity supports that mode. |
| Preconditioning keyword | no | If set, only matching events trigger preconditioning. |

Preconditioning stays off until **Preconditioning enabled** is turned on. During the window ChargePlan turns the charger on so climate runs on wall power. When preconditioning is the only reason to charge, the charger uses its minimum current, typically 6 A. Keep the car charge limit above the current SoC, otherwise some cars will not draw power even with the charger on.

### 7. Delayed top-off

| Field | Required | Notes |
| --- | --- | --- |
| Hold level (%) | yes | Default 80. Used only when **Delayed top-off enabled** is on and the calendar target is higher. |
| Ready before departure (minutes) | yes | Default 30, range 0–120. Top-off is planned to finish at least this many minutes before the event end time. |
| Minimum top-off lead time (minutes) | yes | Default 45. The top-off window starts at least this long before the event end, or earlier when the remaining charge needs more time. |
| Taper start SoC (%) | yes | Default 90. Time estimates use reduced power above this SoC. |
| Taper power factor | yes | Default 0.5. Effective power above the taper start, as a fraction of full charging power. |

</details>

<details>
<summary><strong>How scheduling, partial prices, and fail-safe work</strong></summary>

### Planning algorithm

1. Determine the effective target SoC from the calendar or fallback, then cap it by the car charge limit if needed.
2. Calculate energy needed:  
   `energy_kwh = (target_soc - current_soc) / 100 * usable_battery_kwh / charging_efficiency`
3. Convert that energy to a duration with charging power:  
   `power_kw = phases * voltage * max_current / 1000`
4. Convert the duration to the number of required price slots, rounded up.
5. Select the cheapest slots between now and the departure deadline. Slots can be non-contiguous. Ties keep earlier slots first.
6. If not enough time remains before the deadline, the fail-safe applies.
7. Recalculate when prices change, SoC changes, the calendar changes, the planner is toggled, or **Recalculate schedule now** is pressed.

During a planned slot the charger is on. Outside planned slots it is off, unless solar surplus, negative-price charging, boost, fail-safe, preconditioning, or delayed top-off applies.

If the SoC sensor is stale or missing, ChargePlan does not estimate SoC from charger power, delivered energy, or elapsed time. It keeps the last known SoC for display, marked stale, and follows the plan or fail-safe as if that last fresh value were still current. ChargePlan stops at the target only when a fresh SoC reading reaches it. While SoC is unreliable, the car's own charge limit is the overshoot guard. ChargePlan does not lower that limit. Set the car's charge limit to the desired target, or turn on **Auto-raise car charge limit**, which only raises a writable limit and never lowers it. Auto-raise is off by default.

**Negative-price charging** is opt-in. When enabled, the planner charges while the current price is ≤ 0 €/kWh, the car is home and connected, and SoC is below the configured cap or the car limit.

### Partial prices

Day-ahead prices often arrive later in the day. The planner handles that as follows:

- If some usable prices are already known, but they do not yet cover the time until the deadline, and the deadline is **outside** the safety window, the planner selects the cheapest slots from the known window. It charges during those slots when they are active, then recalculates when a wider window arrives.
- If no usable prices are known and the deadline is outside the safety window, the planner waits and recalculates when prices arrive.
- If prices are missing or incomplete and the deadline is **inside** the safety window, the fail-safe charges immediately.

### Fail-safe

- **Insufficient time:** remaining time before the event end is less than the charging time still needed, or there are fewer usable slots than needed. Mode: `failsafe`, reason `insufficient_time`.
- **Missing prices:** price data is unavailable or does not cover the deadline, and the deadline is within the safety window. Mode: `failsafe`, reason `missing_prices`.
- **Schedule warning** turns on, and the planner logs a warning.
- Fail-safe stops when the target is reached, the car is unplugged, or the triggering condition clears.
- Fail-safe still respects the car charge limit and the shared charger rules.

If current SoC is unknown and the deadline is inside the safety window, the planner also enters fail-safe with reason `missing_prices`.

### How ChargePlan sends commands

ChargePlan sends each command once per window or intent: preconditioning start, charger switch on or off, charging current, phase mode, and a car charge-limit raise. An intent is the target entity, the requested value, and the reason, such as the calendar event, a planned slot, Boost, or stopping unwanted charging. A new requested value, a new calendar event, Boost on or off, plug-in, arriving home, or a changed entity starts a fresh intent. After a command it waits the **Command confirmation time** (default 10 minutes) so a slow cloud car, for example a Polestar that polls about every 5 minutes, can report the new state. If the entity never reports that state, ChargePlan retries the same command at most twice, then stops and adds `command_unconfirmed` to the charging mode warnings. If the entity was seen in the requested state and later changes away, for example because someone turned the climate off or stopped charging, ChargePlan treats that as a manual change and does not send the command again for that same intent. If climate or a switch was already on when the preconditioning window started, ChargePlan treats the window as handled and does not start it again after someone turns it off. For the charger switch, a manual start is respected only when **Allow the planner to stop charging that was started manually** is off. With that option on, ChargePlan stops charging it does not want, including a charger that starts itself after plug-in, once per unwanted start. Ownership and confirmation state are written to disk only when a stored value changes.

### Boost

**Boost / Charge now** charges at full configured power (max current, 3 phases if configured). It overrides the calendar plan, solar surplus, and negative-price charging. It still requires the car to be home and connected, this entry to own the charger, and the car charge limit. Boost turns off when the car is unplugged or reaches the boost target or car limit.

### Preconditioning

Preconditioning starts `lead_time` before the event **end time**. ChargePlan does not turn the climate or switch off when that window ends or when the departure time arrives. The car's own climate timer finishes the session. A `switch.*` entity is turned on at the start of the window. A `climate.*` entity is started with `climate.turn_on` by default, or with the configured HVAC mode when the entity supports it. The start command is sent once per window. If the car is slow to report, ChargePlan waits the confirmation time and retries at most twice. If the climate or switch was already on when the window started, or if somebody turns it off after it was on, ChargePlan does not start it again during that window. If the car turns climate off itself, ChargePlan sends no stop command and clears ownership. If the calendar event moves, only the stored window end is updated. A `button.*` entity is pressed once. While the car is plugged in and this entry owns the charger, the charger is switched on for the whole window even if the target SoC is already reached, so cabin climate can draw from the grid. When preconditioning is the only reason to enable the charger, ChargePlan uses the charger minimum current (typically 6 A). Planned charging, solar surplus, boost, fail-safe, and negative-price charging keep their own current and are not paused by preconditioning. After the window ends, the charger returns to normal planner behaviour.

For cars without their own timer, **Stop preconditioning after** is the fail-safe. Default 35 minutes after ChargePlan started the entity. If the climate or switch ChargePlan started is still on, ChargePlan turns it off with the bounded confirm tracker, and only while ChargePlan still owns it. A manual override is respected. The start time is stored, so a restart during preconditioning keeps the same fail-safe deadline. Ownership and that start time belong to the calendar event. A later event starts its own preconditioning window. If climate is still on when that window starts, ChargePlan keeps it on and starts a new fail-safe timer for the new event.

If the car’s own charge limit equals the current SoC, some cars refuse to draw power even with the charger on. Raise the car limit above the current SoC so climate can use wall power.

The charging mode is `preconditioning` when the window is active and no higher-priority charging reason applies. Otherwise the mode keeps the charging reason and the charging mode sensor sets `preconditioning: true`. ChargePlan turns the charger on for its own preconditioning window.

### Delayed top-off

See [Delayed top-off](#delayed-top-off) for the defaults and the 100% / 80% example. When the feature is on and the calendar target is above the hold level, ChargePlan first charges only to the hold level with the normal cheap-slot and solar strategy. The hold charge is planned to finish before the top-off window. After the hold level is reached, the mode is `holding` and the charger stays off until the window. Solar surplus and negative-price charging also stop at the hold level.

The top-off start is deadline minus the ready-before margin minus the taper-aware charge time, and never later than the minimum lead time. If preconditioning is enabled, the window also starts no later than the preconditioning lead time so cabin climate can overlap with wall-power charging. Inside the window ChargePlan prefers the cheapest known slots and uses mode `top_off`. The charging mode sensor exposes `hold_soc` and `top_off_start`.

Fail-safe still uses the full calendar target and the event end time, so charging starts immediately when the departure target would otherwise be missed. Boost ignores the hold level. The car charge limit is raised to the calendar target only when the top-off phase, fail-safe, or boost starts, if auto-raise is enabled. If the target is at or below the hold level, behaviour is unchanged.

### Control priority

The coordinator evaluates state on every relevant change and at least once per minute:

1. Planner disabled → no charger commands. Mode: `idle`.
2. Charger conflict → no charger commands. Mode: `charger_conflict`.
3. Car not at home → passive. Mode: `away`.
4. Car not connected → passive. Boost turns off. Mode: `unplugged`.
5. Boost enabled and boost target not reached → full configured power. Mode: `boost`.
6. Fail-safe active → full configured power and schedule warning. Mode: `failsafe`.
7. Target reached: keep the charger on at minimum current if preconditioning is active (`preconditioning`), otherwise stop (`target_reached`).
8. Delayed top-off hold reached and the top-off window has not started → stop, unless preconditioning is active. Mode: `holding`.
9. Top-off window active → cheapest slots toward the calendar target. Mode: `top_off`.
10. Deadline plan requires charging now → max current, 3 phases if available. Mode: `dynamic_planned`.
11. Negative-price charging enabled and price ≤ 0 → charge. Mode: `negative_price`.
12. Solar surplus enabled and surplus above the start threshold → surplus-matched current and phases. Mode: `solar_surplus`.
13. Preconditioning window active → keep the charger enabled at minimum current. Mode: `preconditioning`.
14. Otherwise → stop charging if this entry started it. Mode: `idle`.

The deadline plan takes priority over solar-only charging when the calendar target would otherwise be missed.

**Allow the planner to stop charging that was started manually** (`stop_manual_charging`) is enabled by default. ChargePlan therefore pauses chargers that start automatically when plugged in, such as Zaptec Go or Easee, as well as manually started charging, outside planned charging slots. **Boost / Charge now** overrides this setting and charges immediately. Disable the option if ChargePlan should only stop charging that it started itself. On unload or Home Assistant shutdown, it releases the charger claim and does not change the charger state.

</details>

<details>
<summary><strong>Solar surplus and phase switching logic</strong></summary>

Solar surplus charging is opt-in and default off.

**Available surplus** is calculated from P1 net grid power plus current EV charger power:

`surplus_w = max(0, (-P_grid) + P_ev)`

- `P_grid` is positive when importing and negative when exporting.
- Adding `P_ev` keeps the calculation stable while the car is already charging.
- Surplus is never negative: grid import is reported as `0 W`.

**Optional PV inverter cap:**

`effective_surplus_w = max(0, min(surplus_w, P_pv))`

This stops the car from charging on other sources that make grid power negative, such as a home battery. When a PV sensor **is configured** but reports `unavailable` or `unknown` (common at night when the inverter is asleep), `P_pv` is treated as `0 W`, so surplus is capped at `0 W`. The cap is skipped only when no PV sensor is configured.

Hysteresis prevents relay chatter:

- start threshold (default 1400 W) and stop threshold (default 1200 W),
- minimum on and off durations (default 60 s),
- moving average over the configured number of samples (default 3).

If the charger exposes a current `number.*`, the planner sets:

`current_a = floor(surplus_w / (phases * voltage))`, clamped to the charger min and max (typically 6–16 A). Voltage default is 230 V.

If the charger exposes phase mode control, the planner can switch phases:

- 1 phase, 6–16 A ≈ 1.4–3.7 kW, for lower surplus,
- 3 phases, 6–16 A ≈ 4.1–11 kW, for high surplus or for dynamic-price slots.

On a phase-switching charger, solar charging can start on 1 phase when surplus is at least the 1-phase minimum (`min_current * voltage`, typically 1380 W), even if that is below the normal start threshold. A phase-switch cooldown (default 300 s) prevents frequent switching.

Home battery coordination is out of scope for v1.

</details>

<details>
<summary><strong>Multi-car support and car charge-limit handling</strong></summary>

### Multiple cars

- `single_config_entry` is `false`. Create one config entry per car.
- Each entry has its own device, SoC sensor, battery capacity, location sensor, connection sensor, and calendar or keyword filter.
- **Passive by default:** an entry controls the charger only when **that** car is home **and** connected. A car that is away or unplugged never turns off a shared charger and never changes its current or phase setting.
- The integration keeps a charger registry in `hass.data`, keyed by charger switch entity ID. The connected car claims the charger.
- When the owner disconnects or leaves, it releases the claim and stops charging only if it started that charging.
- If more than one car claims the same charger, every involved entry enters `charger_conflict`, sends no charger commands, and logs a warning. The conflict clears when only one claim remains.
- Entries that use different charger switches do not interact.

### Car charge limit

Optional `car_charge_limit_entity`:

- writable `number.*`, for example a limit in steps of 10%, or
- read-only `sensor.*`.

**Calendar target ≤ car limit:** the planner leaves the car limit unchanged and stops through the charger at the exact calendar target.

**Calendar target > car limit:**

- If the entity is a writable `number.*` and **Auto-raise car charge limit enabled** is on, the planner raises the limit to the lowest valid step that is greater than or equal to the target, respecting `step` and `max`. Example: target 95%, step 10% → car limit 100%. The planner then stops through the charger at the exact target SoC.
- If the entity is read-only, auto-raise is off, the target is above `max`, or the service call fails, the planner turns on **Charge limit warning**, logs a warning, and caps the effective planning target at the current car limit.

The planner does not lower the car limit again automatically. A raised limit stays at the raised value, including after the car leaves or the entry is removed. Lowering it could leave a later trip capped, and some cars refuse to charge when the limit equals the current SoC. If no car charge limit entity is configured, the calendar target is used as is.

### Restoring charger current and phases

Before ChargePlan first changes charger current or phase mode, it stores the value that was already set. When the car leaves or unplugs and no other ChargePlan entry still claims that charger, ChargePlan writes that original value back. It does the same when the entry is removed. If the current or phase value is unknown, ChargePlan writes nothing. If someone changed the value after ChargePlan set it, ChargePlan leaves that newer value. A reload or restart does not restore these values, because ChargePlan still owns the session.

</details>

<details>
<summary><strong>Diagnostics, testing, and development</strong></summary>

### Diagnostics

Download diagnostics from the config entry. The dump includes merged configuration, runtime switch and number settings, planner snapshot, and shared charger claims. This integration stores no secrets.

### Architecture

- `__init__.py`: setup, unload, platforms, shared charger registry.
- `coordinator.py`: per-entry `DataUpdateCoordinator`, state subscriptions, priority logic.
- `calendar_parser.py`: calendar events, keyword filter, target SoC, deadline.
- `planner.py`: energy, slots, cheapest selection, boost, fail-safe, delayed top-off. No Home Assistant calls.
- `preconditioning.py`: window from event end time and lead time, keyword trigger, start/stop.
- `price_adapters/`: Zonneplan, Tibber, Nord Pool / ENTSO-e, generic, plus a normalized slot type.
- `solar.py`: surplus, PV bound, `>= 0 W` clamp, hysteresis, current, phases.
- `charger_controller.py`: switch, current, phases, ownership, shared charger registry.
- `charge_limit.py`: keep, raise to the next valid step, or cap and warn.
- `diagnostics.py`: config entry diagnostics.
- `upgrade_notice.py` and `repairs.py`: one-time upgrade notice for delayed top-off.
- `CHANGELOG.md`: unreleased notes for the next GitHub release.

### Installation notes

See [Installation](#installation). ChargePlan is not in the HACS default store yet. Until it is listed, add the GitHub repository as a HACS custom repository or copy the integration files manually. After it is listed, install it by searching for ChargePlan in HACS.

Minimum Home Assistant version: 2026.10.0. Repair issues are linked to their config entry on Home Assistant 2026.11 and later. Translations: 25 European languages (`bg`, `ca`, `cs`, `da`, `de`, `el`, `en`, `es`, `et`, `fi`, `fr`, `hr`, `hu`, `it`, `lt`, `lv`, `nb`, `nl`, `pl`, `pt`, `ro`, `sk`, `sl`, `sv`, `uk`).

### Testing and CI

- Tests use `pytest` and `pytest-homeassistant-custom-component` 0.13.375, which runs against Home Assistant 2026.10.4. Home Assistant 2026.10 requires Python 3.14.2 or newer.
- Coverage includes the planner, partial-price planning, price adapters, calendar parser, solar surplus (including the `>= 0 W` clamp and unavailable PV sensor), presence, charge limit, shared charger conflict, config flow, preconditioning, delayed top-off, the one-time upgrade notice, boost, fail-safe, entities, diagnostics, and the HACS review regression suite.
- `.gitlab-ci.yml` runs `ruff`, `pytest`, hassfest, HACS, and translation validation.
- `.github/workflows/validate.yml` runs hassfest and HACS validation on GitHub.
- `.github/workflows/release.yml` creates a GitHub Release when a version tag (`v*`) is pushed.

```text
ruff check custom_components tests scripts
pytest -q --tb=short
python scripts/validate_hassfest.py
python scripts/validate_hacs.py
python scripts/validate_translations.py
```

### Out of scope for v1

- Home battery coordination.
- Lovelace custom frontend card for the charging schedule.

</details>

## Removing ChargePlan

1. In Home Assistant, go to **Settings → Devices & services**.
2. Open **ChargePlan** and delete each car entry.
3. If you installed with HACS, remove the ChargePlan repository from HACS.
4. If you installed manually, delete `config/custom_components/chargeplan` and restart Home Assistant.

ChargePlan stores no cloud tokens. Removing an entry stops further commands. If ChargePlan started preconditioning, it turns that climate or switch off when the entry is removed.

## Credits

Thanks to everyone who helped improve ChargePlan:

- [@frenck](https://github.com/frenck): review and suggestions during the HACS default inclusion ([hacs/default#17392](https://github.com/hacs/default/pull/17392)).
