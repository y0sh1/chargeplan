# ChargePlan project goals

## KISS first
Keep it simple. Prefer the simplest safe behaviour. Remove a fragile heuristic instead of adding guards around it. Do not add options, fallbacks, or trackers for every reviewer edge case: fix a finding only if it is a real bug or an HA/HACS standards rule, otherwise document the limit. Ask the owner before adding complexity. Each fix round reports what was removed as well as what was added.

Priority order. Each goal has a measurement.

1. **Accepted into the HACS default store with no open frenck remarks.**  
   Measured by: hacs/default PR for ChargePlan merged, and no unresolved review threads from frenck.

2. **Reliably control slow-polling cars (Polestar ~5 min per poll) with bounded confirm-and-retry, never a command every cycle.**  
   Measured by: `tests/test_command_confirmation.py`, `tests/test_hacs_review_regressions.py`, and `tests/test_review_rules.py` (one send per intent, at most two retries, then `command_unconfirmed`).

3. **Charge to target SoC before the calendar event end time at lowest cost (cheap slots and opt-in solar surplus).**  
   Measured by: planner, solar, fail-safe, and end-to-end tests (`tests/test_planner.py`, `tests/test_solar.py`, `tests/test_e2e.py`) showing the target at the event end and cheaper or surplus slots preferred.

4. **Minimum Home Assistant 2026.10, no long backwards compatibility.**  
   Measured by: `hacs.json` `homeassistant` `2026.10.0`, `scripts/check_review_rules.py`, and tests pinned to `pytest-homeassistant-custom-component` 0.13.375.

5. **Keep Bronze and Silver quality scale.**  
   Measured by: `custom_components/chargeplan/quality_scale.yaml` Bronze and Silver rules `done` or `exempt`, CI coverage above 95% overall and per module (`scripts/check_coverage.py`).
