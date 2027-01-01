"""Per-car DataUpdateCoordinator and control loop."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .calendar_parser import CalendarTarget, async_get_calendar_target
from .charge_limit import evaluate_charge_limit
from .charger_controller import (
    ChargerController,
    claim_charger,
    has_conflict,
    owns_charger,
    release_charger,
)
from .command_confirm import ConfirmTracker, IntentIdentity, grace_period
from .const import (
    CONF_BATTERY_CAPACITY,
    CONF_BOOST_TARGET_SOC,
    CONF_CALENDAR_ENTITY,
    CONF_CALENDAR_REFRESH_MINUTES,
    CONF_CAR_CHARGE_LIMIT_ENTITY,
    CONF_CAR_CHARGE_TIMER_ENTITY,
    CONF_CHARGER_CURRENT_ENTITY,
    CONF_CHARGER_POWER_SENSOR,
    CONF_CHARGER_SWITCH,
    CONF_CHARGING_EFFICIENCY,
    CONF_COMMAND_CONFIRMATION_MINUTES,
    CONF_CONNECTED_STATES,
    CONF_CONNECTION_SENSOR,
    CONF_FAILSAFE_SAFETY_WINDOW_HOURS,
    CONF_FALLBACK_BEHAVIOR,
    CONF_FALLBACK_MIN_SOC,
    CONF_HOME_ZONE,
    CONF_LOCATION_ENTITY,
    CONF_NEGATIVE_PRICE_CAP_SOC,
    CONF_P1_EXPORT_POWER_SENSOR,
    CONF_P1_IMPORT_POWER_SENSOR,
    CONF_P1_NET_POWER_SENSOR,
    CONF_PHASE_MODE_ENTITY,
    CONF_PHASE_SWITCH_COOLDOWN_SECONDS,
    CONF_PHASES,
    CONF_PRECONDITION_ENTITY,
    CONF_PRECONDITION_HVAC_MODE,
    CONF_PRECONDITION_KEYWORD,
    CONF_PRECONDITION_LEAD_MINUTES,
    CONF_PRECONDITION_MAX_MINUTES,
    CONF_PRICE_SENSOR,
    CONF_PV_POWER_SENSOR,
    CONF_SOC_SENSOR,
    CONF_SOLAR_MIN_OFF_SECONDS,
    CONF_SOLAR_MIN_ON_SECONDS,
    CONF_SOLAR_SMOOTHING_SAMPLES,
    CONF_SOLAR_START_THRESHOLD_W,
    CONF_SOLAR_STOP_THRESHOLD_W,
    CONF_STOP_MANUAL_CHARGING,
    CONF_TOP_OFF_BUFFER_MINUTES,
    CONF_TOP_OFF_HOLD_SOC,
    CONF_TOP_OFF_MIN_LEAD_MINUTES,
    CONF_TOP_OFF_READY_BEFORE_MINUTES,
    CONF_TOP_OFF_TAPER_POWER_FACTOR,
    CONF_TOP_OFF_TAPER_START_SOC,
    CONF_VOLTAGE,
    DEFAULT_CALENDAR_REFRESH_MINUTES,
    DEFAULT_CHARGING_EFFICIENCY,
    DEFAULT_COMMAND_CONFIRMATION_MINUTES,
    DEFAULT_FAILSAFE_SAFETY_WINDOW_HOURS,
    DEFAULT_FALLBACK_BEHAVIOR,
    DEFAULT_FALLBACK_MIN_SOC,
    DEFAULT_HOME_ZONE,
    DEFAULT_MAX_CURRENT,
    DEFAULT_MIN_CURRENT,
    DEFAULT_NEGATIVE_PRICE_CAP_SOC,
    DEFAULT_PHASE_SWITCH_COOLDOWN_SECONDS,
    DEFAULT_PHASES,
    DEFAULT_PRECONDITION_HVAC_MODE,
    DEFAULT_PRECONDITION_LEAD_MINUTES,
    DEFAULT_PRECONDITION_MAX_MINUTES,
    DEFAULT_SOLAR_MIN_OFF_SECONDS,
    DEFAULT_SOLAR_MIN_ON_SECONDS,
    DEFAULT_SOLAR_SMOOTHING_SAMPLES,
    DEFAULT_SOLAR_START_THRESHOLD_W,
    DEFAULT_SOLAR_STOP_THRESHOLD_W,
    DEFAULT_STOP_MANUAL_CHARGING,
    DEFAULT_TOP_OFF_HOLD_SOC,
    DEFAULT_TOP_OFF_MIN_LEAD_MINUTES,
    DEFAULT_TOP_OFF_READY_BEFORE_MINUTES,
    DEFAULT_TOP_OFF_TAPER_POWER_FACTOR,
    DEFAULT_TOP_OFF_TAPER_START_SOC,
    DEFAULT_VOLTAGE,
    DOMAIN,
    FALLBACK_MINIMUM_SOC,
    MODE_AWAY,
    MODE_BOOST,
    MODE_CHARGER_CONFLICT,
    MODE_DYNAMIC_PLANNED,
    MODE_FAILSAFE,
    MODE_HOLDING,
    MODE_IDLE,
    MODE_NEGATIVE_PRICE,
    MODE_PRECONDITIONING,
    MODE_SOLAR_SURPLUS,
    MODE_TARGET_REACHED,
    MODE_TOP_OFF,
    MODE_UNPLUGGED,
    POWER_PLAUSIBILITY_TOLERANCE,
    UPDATE_INTERVAL,
)
from .helpers import entity_is_missing, merged_config, power_w, split_csv, state_float
from .planner import (
    apply_boost_override,
    boost_should_stop,
    build_plan,
    default_boost_target,
    energy_needed_kwh,
    holding_plan,
    mark_top_off_plan,
    resolve_effective_target,
    resolve_top_off,
)
from .preconditioning import (
    PreconditioningController,
    compute_window,
    should_precondition,
)
from .presence import (
    car_timer_active,
    observe_car_connected,
    observe_car_home,
)
from .price_adapters import parse_prices
from .solar import (
    SolarController,
    SolarDecision,
    apply_pv_bound,
    evaluate_solar,
    grid_power_w,
    surplus_w,
)
from .source_freshness import (
    CHARGER_EXPIRY,
    P1_EXPIRY,
    PRESENCE_EXPIRY,
    PRICE_EXPIRY,
    SOC_EXPIRY,
    Freshness,
    SourceTracker,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class RuntimeSettings:
    """Mutable settings controlled by switch and number entities."""

    planner_enabled: bool = True
    solar_enabled: bool = False
    negative_price_enabled: bool = False
    auto_raise_enabled: bool = False
    preconditioning_enabled: bool = False
    delayed_top_off_enabled: bool = False
    boost_enabled: bool = False
    fallback_min_soc: float = DEFAULT_FALLBACK_MIN_SOC
    max_current: float = DEFAULT_MAX_CURRENT
    boost_target_soc: float | None = None


@dataclass
class PlannerSnapshot:
    """Published planner state for entities and diagnostics."""

    mode: str = MODE_IDLE
    target_soc: float | None = None
    deadline: datetime | None = None
    planned_slots: list[dict[str, Any]] = field(default_factory=list)
    estimated_cost: float | None = None
    surplus_w: float | None = None
    charge_limit_warning: bool = False
    charge_limit_reason: str | None = None
    home_and_plugged: bool = False
    failsafe_active: bool = False
    failsafe_reason: str | None = None
    preconditioning: bool = False
    hold_soc: float | None = None
    top_off_start: datetime | None = None
    car_timer_warning: bool = False
    warnings: list[str] = field(default_factory=list)
    charging: bool = False
    adapter: str | None = None
    calendar_summary: str | None = None


class ChargePlanCoordinator(DataUpdateCoordinator[PlannerSnapshot]):
    """Coordinate calendar, prices, solar, and charger control for one car."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=UPDATE_INTERVAL,
            config_entry=entry,
        )
        self.entry = entry
        self.settings = RuntimeSettings()
        self.snapshot = PlannerSnapshot()
        self._unsub_state = None
        self._calendar_target = CalendarTarget(
            None, None, None, None, DEFAULT_FALLBACK_BEHAVIOR, False, False
        )
        self._calendar_fetched_at: datetime | None = None
        self._force_calendar = True
        self._calendar_manual = True
        self._force_plan = True
        self._charger = ChargerController(hass, merged_config(entry), entry.entry_id)
        self._precondition = PreconditioningController(hass, entry.entry_id)
        self._solar = self._build_solar_controller()
        self._shutting_down = False
        self._last_limit_raise: float | None = None
        self._limit_raise_failed_value: float | None = None
        self._limit_raise_warning_logged = False
        self._limit_confirm = ConfirmTracker()
        self._limit_store: Store[dict[str, Any]] = Store(
            hass, 1, f"{DOMAIN}.{entry.entry_id}.limit"
        )
        self._limit_saved: dict[str, Any] | None = None
        self._last_at_home: bool | None = None
        self._last_connected: bool | None = None
        self._last_should_charge: bool | None = None
        self._last_boost: bool | None = None
        self._last_event_key: str | None = None
        self._last_soc: float | None = None
        self._last_p_grid: float | None = None
        self._calendar_attempted_at: datetime | None = None
        self._calendar_manual = False
        self._deadline_refresh_for: datetime | None = None
        self._deadline_attempt_for: datetime | None = None
        self._listening = False
        self.sources_available = True
        self._soc_tracker = SourceTracker(SOC_EXPIRY)
        self._home_tracker = SourceTracker(PRESENCE_EXPIRY)
        self._connected_tracker = SourceTracker(PRESENCE_EXPIRY)
        self._price_tracker = SourceTracker(PRICE_EXPIRY)
        self._p1_tracker = SourceTracker(P1_EXPIRY)
        self._charger_tracker = SourceTracker(CHARGER_EXPIRY)
        self._climate_tracker = SourceTracker(CHARGER_EXPIRY)
        self._last_slots: list[Any] = []
        self._last_adapter: str | None = None
        self._soc_anchor: float | None = None
        self._delivered_kwh = 0.0
        self._stale_charge_s = 0.0
        self._soc_power_trusted = False
        self._stale_bound_latched = False
        self._last_power_at: datetime | None = None
        self._active_phases = int(merged_config(entry).get(CONF_PHASES, DEFAULT_PHASES))
        self._sources_seen_fresh: set[str] = set()
        self._unavailable_logged: set[str] = set()
        self._option_fallback_min_soc = float(
            merged_config(entry).get(CONF_FALLBACK_MIN_SOC, DEFAULT_FALLBACK_MIN_SOC)
        )
        boost_opt = merged_config(entry).get(CONF_BOOST_TARGET_SOC)
        self._option_boost_target = (
            float(boost_opt) if boost_opt not in (None, "") else None
        )
        self._control_lock = asyncio.Lock()
        config = merged_config(entry)
        self.settings.fallback_min_soc = float(
            config.get(CONF_FALLBACK_MIN_SOC, DEFAULT_FALLBACK_MIN_SOC)
        )
        self.settings.max_current = float(config.get("max_current", DEFAULT_MAX_CURRENT))
        boost = config.get(CONF_BOOST_TARGET_SOC)
        self.settings.boost_target_soc = float(boost) if boost not in (None, "") else None

    def _build_solar_controller(self) -> SolarController:
        config = merged_config(self.entry)
        current_state = self.hass.states.get(config.get(CONF_CHARGER_CURRENT_ENTITY) or "")
        min_current = DEFAULT_MIN_CURRENT
        max_current = int(self.settings.max_current)
        if current_state is not None:
            min_current = int(float(current_state.attributes.get("min", DEFAULT_MIN_CURRENT)))
            max_current = int(
                min(
                    float(current_state.attributes.get("max", DEFAULT_MAX_CURRENT)),
                    self.settings.max_current,
                )
            )
        return SolarController(
            start_threshold_w=float(
                config.get(CONF_SOLAR_START_THRESHOLD_W, DEFAULT_SOLAR_START_THRESHOLD_W)
            ),
            stop_threshold_w=float(
                config.get(CONF_SOLAR_STOP_THRESHOLD_W, DEFAULT_SOLAR_STOP_THRESHOLD_W)
            ),
            min_on=timedelta(
                seconds=int(config.get(CONF_SOLAR_MIN_ON_SECONDS, DEFAULT_SOLAR_MIN_ON_SECONDS))
            ),
            min_off=timedelta(
                seconds=int(config.get(CONF_SOLAR_MIN_OFF_SECONDS, DEFAULT_SOLAR_MIN_OFF_SECONDS))
            ),
            smoothing_samples=int(
                config.get(CONF_SOLAR_SMOOTHING_SAMPLES, DEFAULT_SOLAR_SMOOTHING_SAMPLES)
            ),
            voltage=float(config.get(CONF_VOLTAGE, DEFAULT_VOLTAGE)),
            min_current=min_current,
            max_current=max_current,
            configured_phases=int(config.get(CONF_PHASES, DEFAULT_PHASES)),
            phase_switch_cooldown=timedelta(
                seconds=int(
                    config.get(
                        CONF_PHASE_SWITCH_COOLDOWN_SECONDS,
                        DEFAULT_PHASE_SWITCH_COOLDOWN_SECONDS,
                    )
                )
            ),
        )

    @property
    def config(self) -> dict[str, Any]:
        return merged_config(self.entry)

    def tracked_entities(self) -> list[str]:
        """Return entity IDs that should trigger a refresh."""
        config = self.config
        keys = [
            CONF_SOC_SENSOR,
            CONF_LOCATION_ENTITY,
            CONF_CONNECTION_SENSOR,
            CONF_CAR_CHARGE_LIMIT_ENTITY,
            CONF_CAR_CHARGE_TIMER_ENTITY,
            CONF_CHARGER_SWITCH,
            CONF_CHARGER_POWER_SENSOR,
            CONF_CHARGER_CURRENT_ENTITY,
            CONF_PRICE_SENSOR,
            CONF_CALENDAR_ENTITY,
            CONF_P1_NET_POWER_SENSOR,
            CONF_P1_IMPORT_POWER_SENSOR,
            CONF_P1_EXPORT_POWER_SENSOR,
            CONF_PV_POWER_SENSOR,
            CONF_PRECONDITION_ENTITY,
            CONF_PHASE_MODE_ENTITY,
        ]
        return [config[key] for key in keys if config.get(key)]

    async def async_setup(self) -> None:
        """Subscribe to state changes of configured entities."""
        await self._charger.async_load()
        await self._charger.async_adopt_configured_entities()
        await self._precondition.async_load()
        limit_data = await self._limit_store.async_load() or {}
        if isinstance(limit_data.get("confirm"), dict):
            self._limit_confirm.load_dict(limit_data.get("confirm"))
        raised = limit_data.get("last_limit_raise")
        self._last_limit_raise = float(raised) if raised is not None else None
        self._limit_saved = self._limit_snapshot()

    async def async_start_listening(self) -> None:
        """Subscribe to source entities after config platforms have restored."""
        if self._listening:
            return
        entities = self.tracked_entities()
        if entities:
            self._unsub_state = async_track_state_change_event(
                self.hass, entities, self._handle_state_change
            )
        self._listening = True

    async def async_shutdown_coordinator(self) -> None:
        """Release listeners and the charger claim without changing charger state."""
        self._shutting_down = True
        if self._unsub_state:
            self._unsub_state()
            self._unsub_state = None
        charger = self.config.get(CONF_CHARGER_SWITCH)
        if charger:
            release_charger(self.hass, charger, self.entry.entry_id)

    @callback
    def _handle_state_change(self, event: Event) -> None:
        entity_id = event.data.get("entity_id")
        if entity_id == self.config.get(CONF_CALENDAR_ENTITY):
            self._force_calendar = True
        self._force_plan = True
        self.hass.async_create_task(
            self.async_request_refresh(), "chargeplan state refresh"
        )

    def request_recalculate(self) -> None:
        """Force a new plan on the next refresh."""
        self._force_plan = True
        self._force_calendar = True
        self._calendar_manual = True

    async def _async_update_data(self) -> PlannerSnapshot:
        snapshot = await self._async_run_control_loop()
        self.snapshot = snapshot
        return snapshot

    async def _async_run_control_loop(self) -> PlannerSnapshot:
        async with self._control_lock:
            return await self._async_run_control_loop_locked()

    async def _async_run_control_loop_locked(self) -> PlannerSnapshot:
        config = self.config
        now = dt_util.now()
        snapshot = PlannerSnapshot()
        self._charger.config = config
        self.sources_available = self._sources_available(config)

        await self._async_refresh_calendar(now)
        calendar_target = self._calendar_target

        observed_soc = state_float(self.hass, config.get(CONF_SOC_SENSOR))
        soc_reading = self._soc_tracker.observe(
            observed_soc, now, missing=observed_soc is None
        )
        self._note_source("soc", soc_reading, config.get(CONF_SOC_SENSOR))
        current_soc = self._effective_soc(soc_reading, config, now)
        home_obs = observe_car_home(
            self.hass,
            config.get(CONF_LOCATION_ENTITY),
            config.get(CONF_HOME_ZONE, DEFAULT_HOME_ZONE),
        )
        home_reading = self._home_tracker.observe(
            home_obs, now, missing=home_obs is None
        )
        self._note_source("location", home_reading, config.get(CONF_LOCATION_ENTITY))
        at_home = self._presence_value(home_reading, self._home_tracker)
        connected_obs = observe_car_connected(
            self.hass,
            connection_sensor=config.get(CONF_CONNECTION_SENSOR),
            connected_states=split_csv(config.get(CONF_CONNECTED_STATES)),
            at_home=at_home,
        )
        connected_reading = self._connected_tracker.observe(
            connected_obs, now, missing=connected_obs is None
        )
        self._note_source(
            "connection", connected_reading, config.get(CONF_CONNECTION_SENSOR)
        )
        connected = self._presence_value(connected_reading, self._connected_tracker)
        inputs_fresh = (
            soc_reading.fresh and home_reading.fresh and connected_reading.fresh
        )
        snapshot.home_and_plugged = at_home and connected
        snapshot.car_timer_warning = car_timer_active(
            self.hass, config.get(CONF_CAR_CHARGE_TIMER_ENTITY)
        )
        if snapshot.car_timer_warning:
            snapshot.warnings.append("car_charge_timer_active")
            if not self.snapshot.car_timer_warning:
                _LOGGER.warning(
                    "Car charge timer %s is on; disable it so the planner can use cheap slots and solar surplus",
                    config.get(CONF_CAR_CHARGE_TIMER_ENTITY),
                )

        charger_switch = config.get(CONF_CHARGER_SWITCH)
        charger_observed = self._charger.observe_charger_on() if charger_switch else None
        charger_reading = self._charger_tracker.observe(
            charger_observed, now, missing=charger_observed is None
        )
        self._note_source("charger", charger_reading, charger_switch)
        climate_id = config.get(CONF_PRECONDITION_ENTITY)
        if climate_id:
            climate_state = self.hass.states.get(climate_id)
            climate_missing = climate_state is None or climate_state.state in {
                "unavailable",
                "unknown",
            }
            climate_reading = self._climate_tracker.observe(
                None if climate_missing else climate_state.state,
                now,
                missing=climate_missing,
            )
            self._note_source("climate", climate_reading, climate_id)
        fresh_gone = (home_reading.fresh and not bool(home_reading.value)) or (
            connected_reading.fresh and not bool(connected_reading.value)
        )
        presence_known = home_reading.usable and connected_reading.usable
        if fresh_gone and charger_switch:
            claimed = self.entry.entry_id in (
                self.hass.data.get(DOMAIN, {}).get("chargers", {}).get(charger_switch).claims
                if self.hass.data.get(DOMAIN, {}).get("chargers", {}).get(charger_switch)
                else set()
            )
            if (
                owns_charger(self.hass, charger_switch, self.entry.entry_id)
                or claimed
                or self._charger.started_by_us
            ):
                await self._charger.async_release(stop_if_started=True, restore=True)
            else:
                release_charger(self.hass, charger_switch, self.entry.entry_id)
        elif not presence_known and charger_switch:
            if snapshot.home_and_plugged or self._charger.started_by_us:
                claim_charger(self.hass, charger_switch, self.entry.entry_id)
        elif snapshot.home_and_plugged and charger_switch:
            claim_charger(self.hass, charger_switch, self.entry.entry_id)
        elif charger_switch:
            claimed = self.entry.entry_id in (
                self.hass.data.get(DOMAIN, {}).get("chargers", {}).get(charger_switch).claims
                if self.hass.data.get(DOMAIN, {}).get("chargers", {}).get(charger_switch)
                else set()
            )
            if (
                owns_charger(self.hass, charger_switch, self.entry.entry_id)
                or claimed
                or self._charger.started_by_us
            ):
                await self._charger.async_release(stop_if_started=True, restore=True)
            else:
                release_charger(self.hass, charger_switch, self.entry.entry_id)

        conflict = bool(charger_switch and has_conflict(self.hass, charger_switch))
        owns = bool(charger_switch and owns_charger(self.hass, charger_switch, self.entry.entry_id))

        price_id = config.get(CONF_PRICE_SENSOR) or ""
        price_state = self.hass.states.get(price_id)
        price_missing = price_state is None or price_state.state in {
            "unavailable",
            "unknown",
        }
        price_reading = self._price_tracker.observe(
            None if price_missing else True, now, missing=price_missing
        )
        self._note_source("price", price_reading, price_id)
        if price_reading.fresh:
            slots, adapter_name = parse_prices(price_state, config)
            self._last_slots = slots
            self._last_adapter = adapter_name
        elif price_reading.freshness is Freshness.STALE:
            slots, adapter_name = self._last_slots, self._last_adapter
        else:
            slots, adapter_name = [], self._last_adapter
        snapshot.adapter = adapter_name
        inputs_fresh = inputs_fresh and price_reading.fresh

        car_limit, limit_domain, limit_min, limit_max, limit_step = self._read_car_limit()
        if self._limit_confirm.attempts > 0 and self._last_limit_raise is not None:
            confirmed = (
                car_limit is not None
                and car_limit + 1e-9 >= self._last_limit_raise
            )
            self._limit_confirm.observe(confirmed)
            await self._async_save_limit()
        calendar_soc = calendar_target.target_soc
        fallback = config.get(CONF_FALLBACK_BEHAVIOR, DEFAULT_FALLBACK_BEHAVIOR)
        planning_target = resolve_effective_target(
            calendar_target=calendar_soc,
            fallback=fallback,
            fallback_min_soc=self.settings.fallback_min_soc,
            current_soc=current_soc,
        )
        if planning_target is None and fallback == FALLBACK_MINIMUM_SOC:
            planning_target = self.settings.fallback_min_soc

        precon_lead = timedelta(
            minutes=int(config.get(CONF_PRECONDITION_LEAD_MINUTES, DEFAULT_PRECONDITION_LEAD_MINUTES))
        )
        top_off = resolve_top_off(
            enabled=self.settings.delayed_top_off_enabled,
            hold_soc=float(config.get(CONF_TOP_OFF_HOLD_SOC, DEFAULT_TOP_OFF_HOLD_SOC)),
            current_soc=current_soc,
            target_soc=planning_target,
            deadline=calendar_target.deadline,
            now=now,
            battery_kwh=float(config.get(CONF_BATTERY_CAPACITY, 0) or 0),
            efficiency=float(config.get(CONF_CHARGING_EFFICIENCY, DEFAULT_CHARGING_EFFICIENCY)),
            phases=int(config.get(CONF_PHASES, DEFAULT_PHASES)),
            voltage=float(config.get(CONF_VOLTAGE, DEFAULT_VOLTAGE)),
            max_current=float(self.settings.max_current),
            ready_before=timedelta(
                minutes=int(
                    config.get(
                        CONF_TOP_OFF_READY_BEFORE_MINUTES,
                        config.get(
                            CONF_TOP_OFF_BUFFER_MINUTES,
                            DEFAULT_TOP_OFF_READY_BEFORE_MINUTES,
                        ),
                    )
                )
            ),
            min_lead=timedelta(
                minutes=int(
                    config.get(CONF_TOP_OFF_MIN_LEAD_MINUTES, DEFAULT_TOP_OFF_MIN_LEAD_MINUTES)
                )
            ),
            precondition_lead=precon_lead if self.settings.preconditioning_enabled else None,
            taper_start_soc=float(
                config.get(CONF_TOP_OFF_TAPER_START_SOC, DEFAULT_TOP_OFF_TAPER_START_SOC)
            ),
            taper_power_factor=float(
                config.get(
                    CONF_TOP_OFF_TAPER_POWER_FACTOR, DEFAULT_TOP_OFF_TAPER_POWER_FACTOR
                )
            ),
        )
        snapshot.hold_soc = top_off.hold_soc if top_off.active else None
        snapshot.top_off_start = top_off.start if top_off.active else None
        hold_phase = top_off.active and top_off.phase in {"to_hold", "holding"}
        # One final limit per cycle: raise to the calendar/planning target, not
        # the intermediate hold level and then the full target.
        if hold_phase and not self.settings.boost_enabled:
            limit_target = top_off.hold_soc
        else:
            limit_target = planning_target
        can_command_now = (
            self.settings.planner_enabled
            and at_home
            and connected
            and not self._shutting_down
            and self._startup_sources_ready(config)
        )

        limit_decision = evaluate_charge_limit(
            calendar_target=limit_target,
            car_limit=car_limit,
            entity_domain=limit_domain,
            auto_raise=self.settings.auto_raise_enabled,
            minimum=limit_min,
            maximum=limit_max,
            step=limit_step,
        )
        if limit_decision.raise_to is not None and can_command_now:
            raised = await self._async_raise_car_limit(limit_decision.raise_to)
            if not raised:
                limit_decision = evaluate_charge_limit(
                    calendar_target=limit_target,
                    car_limit=car_limit,
                    entity_domain=limit_domain,
                    auto_raise=self.settings.auto_raise_enabled,
                    minimum=limit_min,
                    maximum=limit_max,
                    step=limit_step,
                    service_failed=True,
                )
            else:
                car_limit = limit_decision.raise_to
        if limit_decision.warning:
            snapshot.charge_limit_warning = True
            snapshot.charge_limit_reason = limit_decision.reason
            snapshot.warnings.append(f"charge_limit:{limit_decision.reason}")
            if (
                not self.snapshot.charge_limit_warning
                or self.snapshot.charge_limit_reason != limit_decision.reason
            ):
                _LOGGER.warning(
                    "Calendar target %s exceeds car charge limit %s (%s); capping the effective target",
                    limit_target,
                    car_limit,
                    limit_decision.reason,
                )
        capped_limit_target = limit_decision.effective_target
        full_limit = evaluate_charge_limit(
            calendar_target=planning_target,
            car_limit=car_limit,
            entity_domain=limit_domain,
            auto_raise=False,
            minimum=limit_min,
            maximum=limit_max,
            step=limit_step,
        )
        effective_target = full_limit.effective_target
        snapshot.target_soc = effective_target
        snapshot.deadline = calendar_target.deadline
        snapshot.calendar_summary = calendar_target.summary

        observed_grid = grid_power_w(
            net_w=power_w(self.hass, config.get(CONF_P1_NET_POWER_SENSOR)),
            import_w=power_w(self.hass, config.get(CONF_P1_IMPORT_POWER_SENSOR)),
            export_w=power_w(self.hass, config.get(CONF_P1_EXPORT_POWER_SENSOR)),
        )
        p1_reading = self._p1_tracker.observe(
            observed_grid, now, missing=observed_grid is None
        )
        self._note_source("p1", p1_reading, config.get(CONF_P1_NET_POWER_SENSOR))
        p_grid = p1_reading.value if p1_reading.usable else None
        p_ev = power_w(self.hass, config.get(CONF_CHARGER_POWER_SENSOR)) or 0.0
        pv_sensor = config.get(CONF_PV_POWER_SENSOR)
        if pv_sensor:
            # Night-time inverters often go unavailable; treat that as 0 W production.
            p_pv = power_w(self.hass, pv_sensor)
            if p_pv is None:
                p_pv = 0.0
        else:
            p_pv = None
        self._solar.max_current = int(self.settings.max_current)
        if self.settings.solar_enabled:
            solar = evaluate_solar(
                self._solar,
                now=now,
                p_grid=p_grid,
                p_ev=p_ev,
                p_pv=p_pv,
                phase_switching=bool(config.get(CONF_PHASE_MODE_ENTITY)),
            )
        else:
            raw = surplus_w(p_grid, p_ev) if p_grid is not None else 0.0
            solar = SolarDecision(
                should_charge=False,
                current_a=None,
                phases=int(config.get(CONF_PHASES, DEFAULT_PHASES)),
                surplus_w=raw,
                effective_surplus_w=apply_pv_bound(raw, p_pv) if p_grid is not None else 0.0,
            )
        snapshot.surplus_w = solar.effective_surplus_w if p_grid is not None else None

        min_current = self._charger_min_current()
        window = compute_window(calendar_target.deadline, precon_lead, now)
        keyword = config.get(CONF_PRECONDITION_KEYWORD) or None
        precondition_ok = should_precondition(
            enabled=self.settings.preconditioning_enabled,
            window_active=window.active,
            keyword_configured=bool(keyword),
            keyword_match=calendar_target.precondition_keyword_match,
            at_home=at_home,
            connected=connected,
            owns_charger=owns and not conflict,
        )

        if self.settings.boost_enabled and planning_target is not None:
            boost_limit = evaluate_charge_limit(
                calendar_target=planning_target,
                car_limit=car_limit,
                entity_domain=limit_domain,
                auto_raise=self.settings.auto_raise_enabled,
                minimum=limit_min,
                maximum=limit_max,
                step=limit_step,
            )
            if boost_limit.raise_to is not None and can_command_now:
                raised = await self._async_raise_car_limit(boost_limit.raise_to)
                if raised:
                    car_limit = boost_limit.raise_to
            full_limit = evaluate_charge_limit(
                calendar_target=planning_target,
                car_limit=car_limit,
                entity_domain=limit_domain,
                auto_raise=False,
            )
            effective_target = full_limit.effective_target
            snapshot.target_soc = effective_target
        if self.settings.boost_enabled:
            boost_target = default_boost_target(
                self.settings.boost_target_soc,
                effective_target,
                car_limit,
            )
            if boost_should_stop(
                connected=connected and at_home,
                current_soc=current_soc,
                boost_target=boost_target,
                car_limit=car_limit,
            ):
                self.settings.boost_enabled = False

        deadline = calendar_target.deadline
        safety = timedelta(
            hours=float(
                config.get(
                    CONF_FAILSAFE_SAFETY_WINDOW_HOURS, DEFAULT_FAILSAFE_SAFETY_WINDOW_HOURS
                )
            )
        )
        plan_kwargs = {
            "now": now,
            "current_soc": current_soc,
            "slots": slots,
            "battery_kwh": float(config.get(CONF_BATTERY_CAPACITY, 0) or 0),
            "efficiency": float(config.get(CONF_CHARGING_EFFICIENCY, DEFAULT_CHARGING_EFFICIENCY)),
            "phases": int(config.get(CONF_PHASES, DEFAULT_PHASES)),
            "voltage": float(config.get(CONF_VOLTAGE, DEFAULT_VOLTAGE)),
            "max_current": float(self.settings.max_current),
            "safety_window": safety,
            "fallback": fallback,
            "negative_price_enabled": self.settings.negative_price_enabled,
            "negative_price_cap": float(
                config.get(CONF_NEGATIVE_PRICE_CAP_SOC, DEFAULT_NEGATIVE_PRICE_CAP_SOC)
            ),
            "car_limit": car_limit,
            "taper_start_soc": float(
                config.get(CONF_TOP_OFF_TAPER_START_SOC, DEFAULT_TOP_OFF_TAPER_START_SOC)
            ),
            "taper_power_factor": float(
                config.get(
                    CONF_TOP_OFF_TAPER_POWER_FACTOR, DEFAULT_TOP_OFF_TAPER_POWER_FACTOR
                )
            ),
        }
        plan = build_plan(target_soc=effective_target, deadline=deadline, **plan_kwargs)
        if plan.mode == MODE_FAILSAFE and hold_phase and planning_target is not None:
            raise_decision = evaluate_charge_limit(
                calendar_target=planning_target,
                car_limit=car_limit,
                entity_domain=limit_domain,
                auto_raise=self.settings.auto_raise_enabled,
                minimum=limit_min,
                maximum=limit_max,
                step=limit_step,
            )
            full_limit = evaluate_charge_limit(
                calendar_target=planning_target,
                car_limit=car_limit,
                entity_domain=limit_domain,
                auto_raise=False,
            )
            effective_target = full_limit.effective_target
            snapshot.target_soc = effective_target
            plan = build_plan(target_soc=effective_target, deadline=deadline, **plan_kwargs)
        if plan.mode != MODE_FAILSAFE and top_off.active and not self.settings.boost_enabled:
            if top_off.phase == "holding":
                plan = holding_plan(top_off.hold_soc or 0)
            elif top_off.phase == "to_hold":
                hold_target = capped_limit_target
                plan = build_plan(
                    target_soc=hold_target,
                    deadline=top_off.planning_deadline,
                    **plan_kwargs,
                )
                if plan.mode == MODE_FAILSAFE:
                    plan.mode = MODE_DYNAMIC_PLANNED
                    plan.charge_now = True
                    plan.failsafe_reason = None
            elif top_off.phase == "top_off":
                if planning_target is not None:
                    raise_decision = evaluate_charge_limit(
                        calendar_target=planning_target,
                        car_limit=car_limit,
                        entity_domain=limit_domain,
                        auto_raise=self.settings.auto_raise_enabled,
                        minimum=limit_min,
                        maximum=limit_max,
                        step=limit_step,
                    )
                    if raise_decision.raise_to is not None and can_command_now:
                        raised = await self._async_raise_car_limit(raise_decision.raise_to)
                        if raised:
                            car_limit = raise_decision.raise_to
                            plan_kwargs["car_limit"] = car_limit
                            full_limit = evaluate_charge_limit(
                                calendar_target=planning_target,
                                car_limit=car_limit,
                                entity_domain=limit_domain,
                                auto_raise=False,
                            )
                            effective_target = full_limit.effective_target
                            snapshot.target_soc = effective_target
                plan = build_plan(target_soc=effective_target, deadline=deadline, **plan_kwargs)
                plan = mark_top_off_plan(plan)
        if self.settings.boost_enabled:
            plan = apply_boost_override(plan, True)

        if self._stale_soc_bound_reached(soc_reading, effective_target, config):
            should_stop_for_bound = True
        else:
            should_stop_for_bound = False
        snapshot.planned_slots = [slot.as_dict() for slot in plan.planned_slots]
        snapshot.estimated_cost = plan.estimated_cost

        mode, should_charge, current_a, phases, failsafe_reason = self._apply_priority(
            planner_enabled=self.settings.planner_enabled,
            conflict=conflict,
            at_home=at_home,
            connected=connected,
            boost=self.settings.boost_enabled,
            plan_mode=plan.mode,
            plan_charge=plan.charge_now,
            failsafe_reason=plan.failsafe_reason,
            target_reached=effective_target is not None
            and current_soc is not None
            and current_soc >= effective_target,
            solar_enabled=self.settings.solar_enabled,
            solar_charge=solar.should_charge,
            precondition_ok=precondition_ok,
            max_current=self.settings.max_current,
            min_current=min_current,
            solar_current=solar.current_a,
            configured_phases=int(config.get(CONF_PHASES, DEFAULT_PHASES)),
            solar_phases=solar.phases,
        )
        if phases is not None:
            self._active_phases = int(phases)
        if should_stop_for_bound:
            self._stale_bound_latched = True
        if self._stale_bound_latched and not soc_reading.fresh:
            should_charge = False

        snapshot.mode = mode
        snapshot.failsafe_active = mode == MODE_FAILSAFE
        snapshot.failsafe_reason = failsafe_reason if snapshot.failsafe_active else None
        snapshot.charging = should_charge
        arrived_home = at_home and self._last_at_home is False
        plugged_in = connected and self._last_connected is False
        desired_changed = (
            self._last_should_charge is not None
            and should_charge != self._last_should_charge
        )
        boost_changed = (
            self._last_boost is not None
            and self.settings.boost_enabled != self._last_boost
        )
        event_key = calendar_target.event_key or calendar_target.summary
        event_changed = (
            self._last_event_key is not None and event_key != self._last_event_key
        )
        # Stale or missing inputs must not look like a new intent.
        if inputs_fresh and (
            arrived_home or plugged_in or desired_changed or boost_changed or event_changed
        ):
            await self._charger.async_reset_intent()
        if plugged_in or boost_changed or event_changed:
            self._limit_confirm.reset()
            self._last_limit_raise = None
            self._limit_raise_failed_value = None
        if home_reading.fresh:
            self._last_at_home = at_home
        if connected_reading.fresh:
            self._last_connected = connected
        if inputs_fresh:
            self._last_should_charge = should_charge
        self._last_boost = self.settings.boost_enabled
        self._last_event_key = event_key
        if precondition_ok and mode in {
            MODE_BOOST,
            MODE_FAILSAFE,
            MODE_DYNAMIC_PLANNED,
            MODE_NEGATIVE_PRICE,
            MODE_SOLAR_SURPLUS,
            MODE_PRECONDITIONING,
            MODE_TOP_OFF,
        }:
            snapshot.preconditioning = True
            if mode != MODE_PRECONDITIONING:
                snapshot.warnings.append("preconditioning")

        if snapshot.failsafe_active and (
            not self.snapshot.failsafe_active
            or self.snapshot.failsafe_reason != snapshot.failsafe_reason
        ):
            _LOGGER.warning("Fail-safe charging active: %s", snapshot.failsafe_reason)

        startup_ready = self._startup_sources_ready(config)
        allow_commands = (
            self.settings.planner_enabled
            and not conflict
            and at_home
            and connected
            and owns
            and not self._shutting_down
            and (startup_ready or mode == MODE_FAILSAFE)
        )
        if not startup_ready and mode != MODE_FAILSAFE:
            allow_commands = False
        if allow_commands:
            intent_reason = (
                "boost"
                if self.settings.boost_enabled
                else f"charge|{event_key or 'none'}"
            )
            await self._charger.async_apply(
                should_charge=should_charge,
                current_a=current_a,
                phases=phases,
                stop_manual=bool(config.get(CONF_STOP_MANUAL_CHARGING, DEFAULT_STOP_MANUAL_CHARGING)),
                allow_commands=True,
                intent_reason=intent_reason,
            )
            if precondition_ok:
                await self._precondition.async_start(
                    self.hass,
                    config.get(CONF_PRECONDITION_ENTITY),
                    window.end,
                    config.get(CONF_PRECONDITION_HVAC_MODE, DEFAULT_PRECONDITION_HVAC_MODE),
                    self._confirmation_minutes(),
                    event_key=event_key,
                )
            await self._precondition.async_maintain(
                self.hass,
                config.get(CONF_PRECONDITION_ENTITY),
                self._precondition_max_minutes(),
                self._confirmation_minutes(),
            )
        elif startup_ready:
            await self._precondition.async_maintain(
                self.hass,
                config.get(CONF_PRECONDITION_ENTITY),
                self._precondition_max_minutes(),
                self._confirmation_minutes(),
            )

        if (
            self._precondition.unconfirmed
            or self._charger.unconfirmed
            or self._limit_confirm.gave_up
        ):
            snapshot.warnings.append("command_unconfirmed")

        self._force_plan = False
        return snapshot

    def _apply_priority(
        self,
        *,
        planner_enabled: bool,
        conflict: bool,
        at_home: bool,
        connected: bool,
        boost: bool,
        plan_mode: str,
        plan_charge: bool,
        failsafe_reason: str | None,
        target_reached: bool,
        solar_enabled: bool,
        solar_charge: bool,
        precondition_ok: bool,
        max_current: float,
        min_current: float,
        solar_current: int | None,
        configured_phases: int,
        solar_phases: int,
    ) -> tuple[str, bool, float | None, int | None, str | None]:
        """Apply README section 3 priority order."""
        full_phases = 3 if configured_phases >= 3 else configured_phases
        if not planner_enabled:
            return MODE_IDLE, False, None, None, None
        if conflict:
            return MODE_CHARGER_CONFLICT, False, None, None, None
        if not at_home:
            return MODE_AWAY, False, None, None, None
        if not connected:
            return MODE_UNPLUGGED, False, None, None, None
        if boost:
            return MODE_BOOST, True, max_current, full_phases, None
        if plan_mode == MODE_FAILSAFE:
            return MODE_FAILSAFE, True, max_current, full_phases, failsafe_reason
        if target_reached:
            if precondition_ok:
                # Minimum current is enough for cabin climate and avoids charging past target.
                return MODE_PRECONDITIONING, True, min_current, full_phases, None
            return MODE_TARGET_REACHED, False, None, None, None
        if plan_mode == MODE_HOLDING:
            if precondition_ok:
                return MODE_PRECONDITIONING, True, min_current, full_phases, None
            return MODE_HOLDING, False, None, None, None
        if plan_mode == MODE_TOP_OFF:
            if plan_charge:
                return MODE_TOP_OFF, True, max_current, full_phases, None
            if precondition_ok:
                return MODE_PRECONDITIONING, True, min_current, full_phases, None
            return MODE_TOP_OFF, False, None, None, None
        if plan_mode == MODE_DYNAMIC_PLANNED and plan_charge:
            return MODE_DYNAMIC_PLANNED, True, max_current, full_phases, None
        if plan_mode == MODE_NEGATIVE_PRICE and plan_charge:
            return MODE_NEGATIVE_PRICE, True, max_current, full_phases, None
        if solar_enabled and solar_charge:
            return MODE_SOLAR_SURPLUS, True, float(solar_current or max_current), solar_phases, None
        if precondition_ok:
            return MODE_PRECONDITIONING, True, min_current, full_phases, None
        return MODE_IDLE, False, None, None, None

    def _charger_min_current(self) -> float:
        """Return the charger minimum current, defaulting to 6 A."""
        entity_id = self.config.get(CONF_CHARGER_CURRENT_ENTITY)
        if not entity_id:
            return float(DEFAULT_MIN_CURRENT)
        state = self.hass.states.get(entity_id)
        if state is None:
            return float(DEFAULT_MIN_CURRENT)
        try:
            return float(state.attributes.get("min", DEFAULT_MIN_CURRENT))
        except (TypeError, ValueError):
            return float(DEFAULT_MIN_CURRENT)

    async def _async_refresh_calendar(self, now: datetime) -> None:
        interval = timedelta(
            minutes=int(
                self.config.get(CONF_CALENDAR_REFRESH_MINUTES, DEFAULT_CALENDAR_REFRESH_MINUTES)
            )
        )
        deadline = self._calendar_target.deadline
        deadline_passed = deadline is not None and dt_util.as_utc(now) >= dt_util.as_utc(
            deadline
        )
        deadline_due = deadline_passed and self._deadline_refresh_for != deadline
        due = (
            self._force_calendar
            or deadline_due
            or self._calendar_fetched_at is None
            or now - self._calendar_fetched_at >= interval
        )
        if not due:
            return
        deadline_attempt_due = deadline_due and self._deadline_attempt_for != deadline
        if (
            not self._calendar_manual
            and not deadline_attempt_due
            and self._calendar_attempted_at is not None
            and now - self._calendar_attempted_at < interval
        ):
            return
        if deadline_due:
            self._deadline_attempt_for = deadline
        self._calendar_attempted_at = now
        self._calendar_manual = False
        calendar_id = self.config.get(CONF_CALENDAR_ENTITY)
        calendar_state = self.hass.states.get(calendar_id) if calendar_id else None
        if calendar_id and (
            calendar_state is None or calendar_state.state in {"unavailable", "unknown"}
        ):
            self._note_source(
                "calendar",
                SourceTracker(None).observe(None, now, missing=True),
                calendar_id,
            )
            return
        target = await async_get_calendar_target(self.hass, self.config, now)
        if target is not None:
            self._calendar_target = target
            self._calendar_fetched_at = now
            self._force_calendar = False
            if deadline_passed:
                self._deadline_refresh_for = deadline
            self._sources_seen_fresh.add("calendar")
            self._note_recovered("calendar", calendar_id)

    def _read_car_limit(self) -> tuple[float | None, str | None, float, float, float]:
        entity_id = self.config.get(CONF_CAR_CHARGE_LIMIT_ENTITY)
        if not entity_id:
            return None, None, 0.0, 100.0, 1.0
        state = self.hass.states.get(entity_id)
        if state is None:
            return None, None, 0.0, 100.0, 1.0
        try:
            value = float(state.state)
        except (TypeError, ValueError):
            return None, None, 0.0, 100.0, 1.0
        domain = entity_id.split(".", 1)[0]
        minimum = float(state.attributes.get("min", 0))
        maximum = float(state.attributes.get("max", 100))
        step = float(state.attributes.get("step", 1))
        return value, domain, minimum, maximum, step

    def _note_source(self, key: str, reading, entity_id: str | None) -> None:
        if reading.fresh:
            self._sources_seen_fresh.add(key)
            self._note_recovered(key, entity_id)
            return
        if key not in self._unavailable_logged:
            _LOGGER.warning("ChargePlan source %s is unavailable", entity_id or key)
            self._unavailable_logged.add(key)

    def _note_recovered(self, key: str, entity_id: str | None) -> None:
        if key in self._unavailable_logged:
            _LOGGER.info("ChargePlan source %s is available again", entity_id or key)
            self._unavailable_logged.discard(key)

    def _startup_sources_ready(self, config: dict[str, Any]) -> bool:
        required = {"soc", "location", "price", "calendar"}
        if config.get(CONF_CONNECTION_SENSOR):
            required.add("connection")
        return required <= self._sources_seen_fresh

    def _presence_value(self, reading, tracker) -> bool:
        """Use the last known presence for control when the reading has expired."""
        if reading.usable:
            return bool(reading.value)
        if tracker.last_value is not None:
            return bool(tracker.last_value)
        return False

    def _configured_max_power_w(self, config: dict[str, Any]) -> float:
        phases = int(config.get(CONF_PHASES, DEFAULT_PHASES))
        voltage = float(config.get(CONF_VOLTAGE, DEFAULT_VOLTAGE))
        return phases * voltage * float(self.settings.max_current)

    def _physical_min_power_w(self, config: dict[str, Any]) -> float:
        """Return the lowest plausible charging power for the active phases."""
        phases = max(int(self._active_phases or config.get(CONF_PHASES, DEFAULT_PHASES)), 1)
        voltage = float(config.get(CONF_VOLTAGE, DEFAULT_VOLTAGE))
        return phases * voltage * float(DEFAULT_MIN_CURRENT)

    def _power_reading_trusted(
        self, measured: float | None, config: dict[str, Any]
    ) -> bool:
        """Trust a power reading only when it is plausible while charging."""
        if measured is None or measured <= 0:
            return False
        if not self._charger.charger_is_on():
            return False
        minimum = self._physical_min_power_w(config) * POWER_PLAUSIBILITY_TOLERANCE
        maximum = self._configured_max_power_w(config)
        return minimum <= measured <= maximum

    def _effective_soc(self, reading, config: dict[str, Any], now: datetime) -> float | None:
        measured = power_w(self.hass, config.get(CONF_CHARGER_POWER_SENSOR))
        max_power = self._configured_max_power_w(config)
        trusted = self._power_reading_trusted(measured, config)
        self._soc_power_trusted = trusted
        elapsed = 0.0
        if self._last_power_at is not None:
            elapsed = max((now - self._last_power_at).total_seconds(), 0)
        if not reading.fresh and self._charger.charger_is_on() and elapsed:
            self._stale_charge_s += elapsed
            if trusted:
                power = min(measured, max_power)
                self._delivered_kwh += power / 1000 * elapsed / 3600
        self._last_power_at = now
        if reading.fresh and reading.value is not None:
            self._soc_anchor = float(reading.value)
            self._delivered_kwh = 0.0
            self._stale_charge_s = 0.0
            self._stale_bound_latched = False
            self._last_soc = self._soc_anchor
            return self._soc_anchor
        if self._soc_anchor is None:
            return None
        if not trusted and self._delivered_kwh <= 0:
            self._last_soc = self._soc_anchor
            return self._soc_anchor
        battery = float(config.get(CONF_BATTERY_CAPACITY, 0) or 0)
        efficiency = float(
            config.get(CONF_CHARGING_EFFICIENCY, DEFAULT_CHARGING_EFFICIENCY)
        )
        if efficiency > 1:
            efficiency = efficiency / 100
        if battery <= 0 or not self._soc_power_trusted:
            return self._soc_anchor
        estimated = self._soc_anchor + (self._delivered_kwh * efficiency / battery) * 100
        self._last_soc = estimated
        return estimated

    def _stale_soc_bound_reached(self, reading, target, config: dict[str, Any]) -> bool:
        """Stop a stale-SoC session once planned energy plus a small margin is reached."""
        if reading.fresh or target is None or self._soc_anchor is None:
            return False
        if not self._soc_power_trusted:
            return False
        if not self._charger.charger_is_on():
            return False
        battery = float(config.get(CONF_BATTERY_CAPACITY, 0) or 0)
        efficiency = float(
            config.get(CONF_CHARGING_EFFICIENCY, DEFAULT_CHARGING_EFFICIENCY)
        )
        if efficiency > 1:
            efficiency /= 100
        planned = energy_needed_kwh(float(target), self._soc_anchor, battery, efficiency)
        if planned <= 0:
            return True
        return self._delivered_kwh >= planned * 1.05

    def _sources_available(self, config: dict[str, Any]) -> bool:
        """Return False when a required source is missing, without stopping control."""
        required = (
            CONF_SOC_SENSOR,
            CONF_LOCATION_ENTITY,
            CONF_CHARGER_SWITCH,
            CONF_PRICE_SENSOR,
            CONF_CALENDAR_ENTITY,
        )
        for key in required:
            entity_id = config.get(key)
            if not entity_id or entity_is_missing(self.hass, entity_id):
                return False
        return True

    def _precondition_max_minutes(self) -> int:
        try:
            value = int(
                self.config.get(
                    CONF_PRECONDITION_MAX_MINUTES, DEFAULT_PRECONDITION_MAX_MINUTES
                )
            )
        except (TypeError, ValueError):
            return DEFAULT_PRECONDITION_MAX_MINUTES
        return min(120, max(10, value))

    def _confirmation_minutes(self) -> int:
        try:
            return int(
                self.config.get(
                    CONF_COMMAND_CONFIRMATION_MINUTES,
                    DEFAULT_COMMAND_CONFIRMATION_MINUTES,
                )
            )
        except (TypeError, ValueError):
            return DEFAULT_COMMAND_CONFIRMATION_MINUTES

    async def _async_raise_car_limit(self, value: float) -> bool:
        entity_id = self.config.get(CONF_CAR_CHARGE_LIMIT_ENTITY)
        if not entity_id or not entity_id.startswith("number."):
            return False
        now = dt_util.now()
        grace = grace_period(self._confirmation_minutes())
        event_key = (
            self._calendar_target.event_key
            or self._calendar_target.summary
            or "calendar"
        )
        reason = "boost" if self.settings.boost_enabled else event_key
        self._limit_confirm.bind(IntentIdentity(entity_id, f"{value:.2f}", reason))
        car_limit, *_rest = self._read_car_limit()
        confirmed = car_limit is not None and car_limit + 1e-9 >= value
        if confirmed and self._limit_confirm.attempts == 0:
            self._limit_confirm.mark_handled()
        self._limit_confirm.observe(confirmed)
        if confirmed:
            self._last_limit_raise = value
            await self._async_save_limit()
            return True
        if self._limit_confirm.override or (
            self._limit_confirm.handled and self._limit_confirm.attempts == 0
        ):
            await self._async_save_limit()
            return False
        if self._limit_confirm.exhausted_without_confirm(now, grace):
            if not self._limit_raise_warning_logged:
                _LOGGER.warning(
                    "Car charge limit %s did not confirm raise to %s after retries",
                    entity_id,
                    value,
                )
                self._limit_raise_warning_logged = True
            await self._async_save_limit()
            return False
        if not self._limit_confirm.should_send(now, grace):
            await self._async_save_limit()
            return self._limit_confirm.attempts > 0 and not self._limit_confirm.gave_up
        try:
            await self.hass.services.async_call(
                "number",
                "set_value",
                {"entity_id": entity_id, "value": value},
                blocking=True,
            )
            self._limit_confirm.record_send(now)
            self._last_limit_raise = value
            self._limit_raise_failed_value = None
            await self._async_save_limit()
            return True
        except HomeAssistantError:
            self._limit_confirm.record_send(now)
            self._last_limit_raise = value
            self._limit_raise_failed_value = value
            if not self._limit_raise_warning_logged:
                _LOGGER.warning(
                    "Failed to raise car charge limit %s", entity_id, exc_info=True
                )
                self._limit_raise_warning_logged = True
            await self._async_save_limit()
            return False

    def _limit_snapshot(self) -> dict[str, Any]:
        return {
            "confirm": self._limit_confirm.as_dict(),
            "last_limit_raise": self._last_limit_raise,
        }

    async def _async_save_limit(self) -> None:
        data = self._limit_snapshot()
        if data == self._limit_saved:
            return
        await self._limit_store.async_save(data)
        self._limit_saved = data
