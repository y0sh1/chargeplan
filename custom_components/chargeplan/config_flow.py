"""Config flow and options flow for ChargePlan."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector

from .const import (
    CONF_ALL_DAY_DEADLINE_TIME,
    CONF_BATTERY_CAPACITY,
    CONF_BOOST_TARGET_SOC,
    CONF_CALENDAR_ENTITY,
    CONF_CALENDAR_KEYWORD,
    CONF_CALENDAR_REFRESH_MINUTES,
    CONF_CAR_CHARGE_LIMIT_ENTITY,
    CONF_CAR_CHARGE_TIMER_ENTITY,
    CONF_CAR_NAME,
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
    CONF_GENERIC_ATTRIBUTE,
    CONF_GENERIC_END_FIELD,
    CONF_GENERIC_PRICE_FIELD,
    CONF_GENERIC_PRICE_MULTIPLIER,
    CONF_GENERIC_START_FIELD,
    CONF_HOME_ZONE,
    CONF_LAST_NOTIFIED_FEATURE,
    CONF_LOCATION_ENTITY,
    CONF_LOOKAHEAD_DAYS,
    CONF_NEGATIVE_PRICE_CAP_SOC,
    CONF_P1_EXPORT_POWER_SENSOR,
    CONF_P1_IMPORT_POWER_SENSOR,
    CONF_P1_NET_POWER_SENSOR,
    CONF_PHASE_1_VALUE,
    CONF_PHASE_3_VALUE,
    CONF_PHASE_MODE_ENTITY,
    CONF_PHASE_SWITCH_COOLDOWN_SECONDS,
    CONF_PHASES,
    CONF_PRECONDITION_ENTITY,
    CONF_PRECONDITION_HVAC_MODE,
    CONF_PRECONDITION_KEYWORD,
    CONF_PRECONDITION_LEAD_MINUTES,
    CONF_PRECONDITION_MAX_MINUTES,
    CONF_PRICE_ADAPTER,
    CONF_PRICE_SENSOR,
    CONF_PV_POWER_SENSOR,
    CONF_SOC_SENSOR,
    CONF_SOLAR_MIN_OFF_SECONDS,
    CONF_SOLAR_MIN_ON_SECONDS,
    CONF_SOLAR_SMOOTHING_SAMPLES,
    CONF_SOLAR_START_THRESHOLD_W,
    CONF_SOLAR_STOP_THRESHOLD_W,
    CONF_STOP_MANUAL_CHARGING,
    CONF_TOP_OFF_HOLD_SOC,
    CONF_TOP_OFF_MIN_LEAD_MINUTES,
    CONF_TOP_OFF_READY_BEFORE_MINUTES,
    CONF_TOP_OFF_TAPER_POWER_FACTOR,
    CONF_TOP_OFF_TAPER_START_SOC,
    CONF_VOLTAGE,
    DEFAULT_ALL_DAY_DEADLINE_TIME,
    DEFAULT_CALENDAR_REFRESH_MINUTES,
    DEFAULT_CHARGING_EFFICIENCY,
    DEFAULT_COMMAND_CONFIRMATION_MINUTES,
    DEFAULT_CONNECTED_STATES,
    DEFAULT_FAILSAFE_SAFETY_WINDOW_HOURS,
    DEFAULT_FALLBACK_BEHAVIOR,
    DEFAULT_FALLBACK_MIN_SOC,
    DEFAULT_GENERIC_PRICE_MULTIPLIER,
    DEFAULT_HOME_ZONE,
    DEFAULT_LOOKAHEAD_DAYS,
    DEFAULT_NEGATIVE_PRICE_CAP_SOC,
    DEFAULT_PHASE_SWITCH_COOLDOWN_SECONDS,
    DEFAULT_PHASES,
    DEFAULT_PRECONDITION_HVAC_MODE,
    DEFAULT_PRECONDITION_LEAD_MINUTES,
    DEFAULT_PRECONDITION_MAX_MINUTES,
    DEFAULT_PRICE_ADAPTER,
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
    FALLBACK_BEHAVIORS,
    FEATURE_DELAYED_TOP_OFF,
    PRICE_ADAPTERS,
)

OPTIONAL_ENTITY_FIELDS = {
    CONF_CONNECTION_SENSOR: ("binary_sensor", "sensor"),
    CONF_CAR_CHARGE_LIMIT_ENTITY: ("number", "sensor"),
    CONF_CAR_CHARGE_TIMER_ENTITY: ("switch", "binary_sensor", "input_boolean"),
    CONF_CHARGER_POWER_SENSOR: ("sensor",),
    CONF_CHARGER_CURRENT_ENTITY: ("number",),
    CONF_PHASE_MODE_ENTITY: ("select", "number", "switch", "sensor"),
    CONF_P1_NET_POWER_SENSOR: ("sensor",),
    CONF_P1_IMPORT_POWER_SENSOR: ("sensor",),
    CONF_P1_EXPORT_POWER_SENSOR: ("sensor",),
    CONF_PV_POWER_SENSOR: ("sensor",),
    CONF_PRECONDITION_ENTITY: ("switch", "climate", "button"),
}

REQUIRED_ENTITY_FIELDS = {
    CONF_SOC_SENSOR: ("sensor",),
    CONF_LOCATION_ENTITY: ("device_tracker", "person"),
    CONF_HOME_ZONE: ("zone",),
    CONF_CHARGER_SWITCH: ("switch",),
    CONF_PRICE_SENSOR: ("sensor",),
    CONF_CALENDAR_ENTITY: ("calendar",),
}


def _entity_selector(domains: list[str] | tuple[str, ...]) -> selector.EntitySelector:
    return selector.EntitySelector(selector.EntitySelectorConfig(domain=list(domains)))


def _optional(key: str, suggested: Any = None) -> vol.Optional:
    """Optional field that can be cleared; suggested_value only prefills the form."""
    if suggested in (None, ""):
        return vol.Optional(key)
    return vol.Optional(key, description={"suggested_value": suggested})


OPTIONAL_FIELDS_BY_STEP: dict[str, tuple[str, ...]] = {
    "user": (
        CONF_CONNECTION_SENSOR,
        CONF_CONNECTED_STATES,
        CONF_CAR_CHARGE_LIMIT_ENTITY,
        CONF_CAR_CHARGE_TIMER_ENTITY,
    ),
    "charger": (
        CONF_CHARGER_POWER_SENSOR,
        CONF_CHARGER_CURRENT_ENTITY,
        CONF_PHASE_MODE_ENTITY,
        CONF_PHASE_1_VALUE,
        CONF_PHASE_3_VALUE,
        CONF_STOP_MANUAL_CHARGING,
        CONF_COMMAND_CONFIRMATION_MINUTES,
    ),
    "prices": (
        CONF_BOOST_TARGET_SOC,
        CONF_GENERIC_ATTRIBUTE,
        CONF_GENERIC_START_FIELD,
        CONF_GENERIC_END_FIELD,
        CONF_GENERIC_PRICE_FIELD,
        CONF_GENERIC_PRICE_MULTIPLIER,
    ),
    "calendar": (CONF_CALENDAR_KEYWORD,),
    "solar": (
        CONF_P1_NET_POWER_SENSOR,
        CONF_P1_IMPORT_POWER_SENSOR,
        CONF_P1_EXPORT_POWER_SENSOR,
        CONF_PV_POWER_SENSOR,
    ),
    "preconditioning": (CONF_PRECONDITION_ENTITY, CONF_PRECONDITION_KEYWORD),
}


def ev_schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    defaults = defaults or {}
    return vol.Schema(
        {
            vol.Required(CONF_CAR_NAME, default=defaults.get(CONF_CAR_NAME, "")): str,
            vol.Required(
                CONF_SOC_SENSOR, default=defaults.get(CONF_SOC_SENSOR)
            ): _entity_selector(("sensor",)),
            vol.Required(
                CONF_BATTERY_CAPACITY, default=defaults.get(CONF_BATTERY_CAPACITY, 60)
            ): vol.All(vol.Coerce(float), vol.Range(min=1, max=300)),
            vol.Required(
                CONF_LOCATION_ENTITY, default=defaults.get(CONF_LOCATION_ENTITY)
            ): _entity_selector(("device_tracker", "person")),
            vol.Required(
                CONF_HOME_ZONE, default=defaults.get(CONF_HOME_ZONE, DEFAULT_HOME_ZONE)
            ): _entity_selector(("zone",)),
            _optional(
                CONF_CONNECTION_SENSOR, defaults.get(CONF_CONNECTION_SENSOR, "")
            ): _entity_selector(OPTIONAL_ENTITY_FIELDS[CONF_CONNECTION_SENSOR]),
            _optional(
                CONF_CONNECTED_STATES,
                defaults.get(CONF_CONNECTED_STATES, DEFAULT_CONNECTED_STATES),
            ): str,
            _optional(
                CONF_CAR_CHARGE_LIMIT_ENTITY,
                defaults.get(CONF_CAR_CHARGE_LIMIT_ENTITY, ""),
            ): _entity_selector(OPTIONAL_ENTITY_FIELDS[CONF_CAR_CHARGE_LIMIT_ENTITY]),
            _optional(
                CONF_CAR_CHARGE_TIMER_ENTITY,
                defaults.get(CONF_CAR_CHARGE_TIMER_ENTITY, ""),
            ): _entity_selector(OPTIONAL_ENTITY_FIELDS[CONF_CAR_CHARGE_TIMER_ENTITY]),
        }
    )


def charger_schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    defaults = defaults or {}
    return vol.Schema(
        {
            vol.Required(
                CONF_CHARGER_SWITCH, default=defaults.get(CONF_CHARGER_SWITCH)
            ): _entity_selector(("switch",)),
            _optional(
                CONF_CHARGER_POWER_SENSOR,
                defaults.get(CONF_CHARGER_POWER_SENSOR, ""),
            ): _entity_selector(OPTIONAL_ENTITY_FIELDS[CONF_CHARGER_POWER_SENSOR]),
            _optional(
                CONF_CHARGER_CURRENT_ENTITY,
                defaults.get(CONF_CHARGER_CURRENT_ENTITY, ""),
            ): _entity_selector(OPTIONAL_ENTITY_FIELDS[CONF_CHARGER_CURRENT_ENTITY]),
            vol.Required(
                CONF_PHASES, default=defaults.get(CONF_PHASES, DEFAULT_PHASES)
            ): vol.In([1, 3]),
            vol.Required(
                CONF_VOLTAGE, default=defaults.get(CONF_VOLTAGE, DEFAULT_VOLTAGE)
            ): vol.All(vol.Coerce(float), vol.Range(min=100, max=500)),
            vol.Required(
                CONF_CHARGING_EFFICIENCY,
                default=defaults.get(CONF_CHARGING_EFFICIENCY, DEFAULT_CHARGING_EFFICIENCY),
            ): vol.All(vol.Coerce(float), vol.Range(min=0.5, max=1.0)),
            _optional(
                CONF_PHASE_MODE_ENTITY, defaults.get(CONF_PHASE_MODE_ENTITY, "")
            ): _entity_selector(OPTIONAL_ENTITY_FIELDS[CONF_PHASE_MODE_ENTITY]),
            _optional(
                CONF_PHASE_1_VALUE, defaults.get(CONF_PHASE_1_VALUE, "1")
            ): str,
            _optional(
                CONF_PHASE_3_VALUE, defaults.get(CONF_PHASE_3_VALUE, "3")
            ): str,
            vol.Optional(
                CONF_STOP_MANUAL_CHARGING,
                description={
                    "suggested_value": defaults.get(
                        CONF_STOP_MANUAL_CHARGING, DEFAULT_STOP_MANUAL_CHARGING
                    )
                },
            ): bool,
            vol.Optional(
                CONF_COMMAND_CONFIRMATION_MINUTES,
                description={
                    "suggested_value": defaults.get(
                        CONF_COMMAND_CONFIRMATION_MINUTES,
                        DEFAULT_COMMAND_CONFIRMATION_MINUTES,
                    )
                },
            ): vol.All(vol.Coerce(int), vol.Range(min=2, max=30)),
        }
    )


def prices_schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    defaults = defaults or {}
    return vol.Schema(
        {
            vol.Required(
                CONF_PRICE_SENSOR, default=defaults.get(CONF_PRICE_SENSOR)
            ): _entity_selector(("sensor",)),
            vol.Required(
                CONF_PRICE_ADAPTER,
                default=defaults.get(CONF_PRICE_ADAPTER, DEFAULT_PRICE_ADAPTER),
            ): vol.In(PRICE_ADAPTERS),
            _optional(
                CONF_GENERIC_ATTRIBUTE, defaults.get(CONF_GENERIC_ATTRIBUTE, "forecast")
            ): str,
            _optional(
                CONF_GENERIC_START_FIELD,
                defaults.get(CONF_GENERIC_START_FIELD, "start"),
            ): str,
            _optional(
                CONF_GENERIC_END_FIELD, defaults.get(CONF_GENERIC_END_FIELD, "end")
            ): str,
            _optional(
                CONF_GENERIC_PRICE_FIELD,
                defaults.get(CONF_GENERIC_PRICE_FIELD, "price"),
            ): str,
            vol.Optional(
                CONF_GENERIC_PRICE_MULTIPLIER,
                description={
                    "suggested_value": defaults.get(
                        CONF_GENERIC_PRICE_MULTIPLIER, DEFAULT_GENERIC_PRICE_MULTIPLIER
                    )
                },
            ): vol.Coerce(float),
            vol.Required(
                CONF_NEGATIVE_PRICE_CAP_SOC,
                default=defaults.get(CONF_NEGATIVE_PRICE_CAP_SOC, DEFAULT_NEGATIVE_PRICE_CAP_SOC),
            ): vol.Coerce(float),
            vol.Required(
                CONF_FAILSAFE_SAFETY_WINDOW_HOURS,
                default=defaults.get(
                    CONF_FAILSAFE_SAFETY_WINDOW_HOURS, DEFAULT_FAILSAFE_SAFETY_WINDOW_HOURS
                ),
            ): vol.Coerce(float),
            _optional(
                CONF_BOOST_TARGET_SOC, defaults.get(CONF_BOOST_TARGET_SOC, "")
            ): str,
        }
    )


def calendar_schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    defaults = defaults or {}
    return vol.Schema(
        {
            vol.Required(
                CONF_CALENDAR_ENTITY, default=defaults.get(CONF_CALENDAR_ENTITY)
            ): _entity_selector(("calendar",)),
            _optional(
                CONF_CALENDAR_KEYWORD, defaults.get(CONF_CALENDAR_KEYWORD, "")
            ): str,
            vol.Required(
                CONF_LOOKAHEAD_DAYS,
                default=defaults.get(CONF_LOOKAHEAD_DAYS, DEFAULT_LOOKAHEAD_DAYS),
            ): vol.All(vol.Coerce(int), vol.Range(min=1, max=14)),
            vol.Required(
                CONF_ALL_DAY_DEADLINE_TIME,
                default=defaults.get(
                    CONF_ALL_DAY_DEADLINE_TIME, DEFAULT_ALL_DAY_DEADLINE_TIME
                ),
            ): selector.TimeSelector(),
            vol.Required(
                CONF_FALLBACK_BEHAVIOR,
                default=defaults.get(CONF_FALLBACK_BEHAVIOR, DEFAULT_FALLBACK_BEHAVIOR),
            ): vol.In(FALLBACK_BEHAVIORS),
            vol.Required(
                CONF_FALLBACK_MIN_SOC,
                default=defaults.get(CONF_FALLBACK_MIN_SOC, DEFAULT_FALLBACK_MIN_SOC),
            ): vol.All(vol.Coerce(float), vol.Range(min=1, max=100)),
            vol.Required(
                CONF_CALENDAR_REFRESH_MINUTES,
                default=defaults.get(
                    CONF_CALENDAR_REFRESH_MINUTES, DEFAULT_CALENDAR_REFRESH_MINUTES
                ),
            ): vol.All(vol.Coerce(int), vol.Range(min=1, max=120)),
        }
    )


def solar_schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    defaults = defaults or {}
    return vol.Schema(
        {
            _optional(
                CONF_P1_NET_POWER_SENSOR,
                defaults.get(CONF_P1_NET_POWER_SENSOR, ""),
            ): _entity_selector(OPTIONAL_ENTITY_FIELDS[CONF_P1_NET_POWER_SENSOR]),
            _optional(
                CONF_P1_IMPORT_POWER_SENSOR,
                defaults.get(CONF_P1_IMPORT_POWER_SENSOR, ""),
            ): _entity_selector(OPTIONAL_ENTITY_FIELDS[CONF_P1_IMPORT_POWER_SENSOR]),
            _optional(
                CONF_P1_EXPORT_POWER_SENSOR,
                defaults.get(CONF_P1_EXPORT_POWER_SENSOR, ""),
            ): _entity_selector(OPTIONAL_ENTITY_FIELDS[CONF_P1_EXPORT_POWER_SENSOR]),
            _optional(
                CONF_PV_POWER_SENSOR, defaults.get(CONF_PV_POWER_SENSOR, "")
            ): _entity_selector(OPTIONAL_ENTITY_FIELDS[CONF_PV_POWER_SENSOR]),
            vol.Required(
                CONF_SOLAR_START_THRESHOLD_W,
                default=defaults.get(
                    CONF_SOLAR_START_THRESHOLD_W, DEFAULT_SOLAR_START_THRESHOLD_W
                ),
            ): vol.Coerce(float),
            vol.Required(
                CONF_SOLAR_STOP_THRESHOLD_W,
                default=defaults.get(
                    CONF_SOLAR_STOP_THRESHOLD_W, DEFAULT_SOLAR_STOP_THRESHOLD_W
                ),
            ): vol.Coerce(float),
            vol.Required(
                CONF_SOLAR_MIN_ON_SECONDS,
                default=defaults.get(CONF_SOLAR_MIN_ON_SECONDS, DEFAULT_SOLAR_MIN_ON_SECONDS),
            ): vol.Coerce(int),
            vol.Required(
                CONF_SOLAR_MIN_OFF_SECONDS,
                default=defaults.get(
                    CONF_SOLAR_MIN_OFF_SECONDS, DEFAULT_SOLAR_MIN_OFF_SECONDS
                ),
            ): vol.Coerce(int),
            vol.Required(
                CONF_SOLAR_SMOOTHING_SAMPLES,
                default=defaults.get(
                    CONF_SOLAR_SMOOTHING_SAMPLES, DEFAULT_SOLAR_SMOOTHING_SAMPLES
                ),
            ): vol.Coerce(int),
            vol.Required(
                CONF_PHASE_SWITCH_COOLDOWN_SECONDS,
                default=defaults.get(
                    CONF_PHASE_SWITCH_COOLDOWN_SECONDS,
                    DEFAULT_PHASE_SWITCH_COOLDOWN_SECONDS,
                ),
            ): vol.Coerce(int),
        }
    )


def precondition_schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    defaults = defaults or {}
    return vol.Schema(
        {
            _optional(
                CONF_PRECONDITION_ENTITY,
                defaults.get(CONF_PRECONDITION_ENTITY, ""),
            ): _entity_selector(OPTIONAL_ENTITY_FIELDS[CONF_PRECONDITION_ENTITY]),
            vol.Required(
                CONF_PRECONDITION_LEAD_MINUTES,
                default=defaults.get(
                    CONF_PRECONDITION_LEAD_MINUTES, DEFAULT_PRECONDITION_LEAD_MINUTES
                ),
            ): vol.Coerce(int),
            vol.Required(
                CONF_PRECONDITION_MAX_MINUTES,
                default=defaults.get(
                    CONF_PRECONDITION_MAX_MINUTES, DEFAULT_PRECONDITION_MAX_MINUTES
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=10, max=120, step=1, mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Required(
                CONF_PRECONDITION_HVAC_MODE,
                default=defaults.get(
                    CONF_PRECONDITION_HVAC_MODE, DEFAULT_PRECONDITION_HVAC_MODE
                ),
            ): vol.In(["turn_on", "auto", "heat_cool", "heat", "cool"]),
            _optional(
                CONF_PRECONDITION_KEYWORD,
                defaults.get(CONF_PRECONDITION_KEYWORD, ""),
            ): str,
        }
    )


def top_off_schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    defaults = defaults or {}
    return vol.Schema(
        {
            vol.Required(
                CONF_TOP_OFF_HOLD_SOC,
                default=defaults.get(CONF_TOP_OFF_HOLD_SOC, DEFAULT_TOP_OFF_HOLD_SOC),
            ): vol.All(vol.Coerce(float), vol.Range(min=1, max=100)),
            vol.Required(
                CONF_TOP_OFF_READY_BEFORE_MINUTES,
                default=defaults.get(
                    CONF_TOP_OFF_READY_BEFORE_MINUTES,
                    defaults.get("top_off_buffer_minutes", DEFAULT_TOP_OFF_READY_BEFORE_MINUTES),
                ),
            ): vol.All(vol.Coerce(int), vol.Range(min=0, max=120)),
            vol.Required(
                CONF_TOP_OFF_MIN_LEAD_MINUTES,
                default=defaults.get(
                    CONF_TOP_OFF_MIN_LEAD_MINUTES, DEFAULT_TOP_OFF_MIN_LEAD_MINUTES
                ),
            ): vol.Coerce(int),
            vol.Required(
                CONF_TOP_OFF_TAPER_START_SOC,
                default=defaults.get(
                    CONF_TOP_OFF_TAPER_START_SOC, DEFAULT_TOP_OFF_TAPER_START_SOC
                ),
            ): vol.All(vol.Coerce(float), vol.Range(min=1, max=100)),
            vol.Required(
                CONF_TOP_OFF_TAPER_POWER_FACTOR,
                default=defaults.get(
                    CONF_TOP_OFF_TAPER_POWER_FACTOR, DEFAULT_TOP_OFF_TAPER_POWER_FACTOR
                ),
            ): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=1.0)),
        }
    )


def _clean(user_input: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for key, value in user_input.items():
        if value == "":
            continue
        cleaned[key] = value
    return cleaned


def _boost_target_error(value: Any) -> dict[str, str]:
    """Return a field error when Boost target SoC is not a percentage."""
    if value in (None, ""):
        return {}
    try:
        number = float(value)
    except (TypeError, ValueError):
        return {CONF_BOOST_TARGET_SOC: "invalid_boost_target"}
    if not 1 <= number <= 100:
        return {CONF_BOOST_TARGET_SOC: "invalid_boost_target"}
    return {}


def validate_entities(
    hass: HomeAssistant,
    data: dict[str, Any],
    required_fields: tuple[str, ...] | None = None,
) -> dict[str, str]:
    """Validate that configured entities exist and have the expected domain."""
    errors: dict[str, str] = {}
    required = required_fields or tuple(
        field for field in REQUIRED_ENTITY_FIELDS if field in data
    )
    for field in required:
        domains = REQUIRED_ENTITY_FIELDS[field]
        entity_id = data.get(field)
        if not entity_id:
            errors[field] = "entity_required"
            continue
        if hass.states.get(entity_id) is None:
            errors[field] = "entity_not_found"
            continue
        if entity_id.split(".", 1)[0] not in domains:
            errors[field] = "invalid_domain"
    for field, domains in OPTIONAL_ENTITY_FIELDS.items():
        if field not in data:
            continue
        entity_id = data.get(field)
        if not entity_id:
            continue
        if hass.states.get(entity_id) is None:
            errors[field] = "entity_not_found"
            continue
        if entity_id.split(".", 1)[0] not in domains:
            errors[field] = "invalid_domain"
    return errors


def _duplicate_entry(
    hass: HomeAssistant,
    soc_sensor: str,
    charger_switch: str,
    current_entry_id: str | None = None,
) -> bool:
    for entry in hass.config_entries.async_entries(DOMAIN):
        if current_entry_id and entry.entry_id == current_entry_id:
            continue
        data = {**entry.data, **entry.options}
        if data.get(CONF_SOC_SENSOR) == soc_sensor and data.get(CONF_CHARGER_SWITCH) == charger_switch:
            return True
    return False


class ChargePlanConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the ChargePlan config flow."""

    VERSION = 1
    MINOR_VERSION = 2

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._reconfigure = False

    def _form_defaults(self, user_input: dict[str, Any] | None) -> dict[str, Any] | None:
        if user_input is not None:
            return user_input
        if self._reconfigure:
            return self._data
        return None

    def _store_step(self, step_id: str, cleaned: dict[str, Any]) -> None:
        if self._reconfigure:
            for key in OPTIONAL_FIELDS_BY_STEP.get(step_id, ()):
                if key not in cleaned:
                    self._data[key] = ""
        self._data.update(cleaned)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None):
        """Start reconfiguration. Home Assistant may pass unexpected first input."""
        entry = self._get_reconfigure_entry()
        self._reconfigure = True
        self._data = {**entry.data, **entry.options}
        return await self.async_step_user()

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}
        if user_input is not None:
            cleaned = _clean(user_input)
            errors = validate_entities(
                self.hass,
                cleaned,
                (CONF_SOC_SENSOR, CONF_LOCATION_ENTITY, CONF_HOME_ZONE),
            )
            if not errors:
                self._store_step("user", cleaned)
                return await self.async_step_charger()
        return self.async_show_form(
            step_id="user",
            data_schema=ev_schema(self._form_defaults(user_input)),
            errors=errors,
        )

    async def async_step_charger(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}
        if user_input is not None:
            cleaned = _clean(user_input)
            errors = validate_entities(self.hass, cleaned, (CONF_CHARGER_SWITCH,))
            if not errors:
                current_id = (
                    self._get_reconfigure_entry().entry_id if self._reconfigure else None
                )
                if _duplicate_entry(
                    self.hass,
                    self._data[CONF_SOC_SENSOR],
                    cleaned[CONF_CHARGER_SWITCH],
                    current_id,
                ):
                    return self.async_abort(reason="already_configured")
                self._store_step("charger", cleaned)
                return await self.async_step_prices()
        return self.async_show_form(
            step_id="charger",
            data_schema=charger_schema(self._form_defaults(user_input)),
            errors=errors,
        )

    async def async_step_prices(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}
        if user_input is not None:
            cleaned = _clean(user_input)
            errors = validate_entities(self.hass, cleaned, (CONF_PRICE_SENSOR,))
            errors.update(_boost_target_error(cleaned.get(CONF_BOOST_TARGET_SOC)))
            if not errors:
                self._store_step("prices", cleaned)
                return await self.async_step_calendar()
        return self.async_show_form(
            step_id="prices",
            data_schema=prices_schema(self._form_defaults(user_input)),
            errors=errors,
        )

    async def async_step_calendar(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}
        if user_input is not None:
            cleaned = _clean(user_input)
            errors = validate_entities(
                self.hass, {**self._data, **cleaned}, (CONF_CALENDAR_ENTITY,)
            )
            if not errors:
                self._store_step("calendar", cleaned)
                return await self.async_step_solar()
        return self.async_show_form(
            step_id="calendar",
            data_schema=calendar_schema(self._form_defaults(user_input)),
            errors=errors,
        )

    async def async_step_solar(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}
        if user_input is not None:
            cleaned = _clean(user_input)
            errors = validate_entities(self.hass, cleaned)
            if not errors:
                self._store_step("solar", cleaned)
                return await self.async_step_preconditioning()
        return self.async_show_form(
            step_id="solar",
            data_schema=solar_schema(self._form_defaults(user_input)),
            errors=errors,
        )

    async def async_step_preconditioning(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}
        if user_input is not None:
            cleaned = _clean(user_input)
            errors = validate_entities(self.hass, cleaned)
            if not errors:
                self._store_step("preconditioning", cleaned)
                return await self.async_step_top_off()
        return self.async_show_form(
            step_id="preconditioning",
            data_schema=precondition_schema(self._form_defaults(user_input)),
            errors=errors,
        )

    async def async_step_top_off(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            self._data.update(_clean(user_input))
            unique = f"{self._data[CONF_SOC_SENSOR]}|{self._data[CONF_CHARGER_SWITCH]}"
            if self._reconfigure:
                entry = self._get_reconfigure_entry()
                if _duplicate_entry(
                    self.hass,
                    self._data[CONF_SOC_SENSOR],
                    self._data[CONF_CHARGER_SWITCH],
                    entry.entry_id,
                ):
                    return self.async_abort(reason="already_configured")
                await self.async_set_unique_id(unique)
                data = {
                    **self._data,
                    CONF_LAST_NOTIFIED_FEATURE: entry.data.get(
                        CONF_LAST_NOTIFIED_FEATURE,
                        entry.options.get(
                            CONF_LAST_NOTIFIED_FEATURE, FEATURE_DELAYED_TOP_OFF
                        ),
                    ),
                }
                return self.async_update_reload_and_abort(
                    entry,
                    unique_id=unique,
                    title=self._data[CONF_CAR_NAME],
                    data=data,
                    options={},
                )
            await self.async_set_unique_id(unique)
            self._abort_if_unique_id_configured()
            data = {
                **self._data,
                CONF_LAST_NOTIFIED_FEATURE: FEATURE_DELAYED_TOP_OFF,
            }
            return self.async_create_entry(title=self._data[CONF_CAR_NAME], data=data)
        return self.async_show_form(
            step_id="top_off",
            data_schema=top_off_schema(self._form_defaults(user_input)),
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        return ChargePlanOptionsFlow()


class ChargePlanOptionsFlow(config_entries.OptionsFlowWithReload):
    """Allow changing every setting after setup."""

    def _current(self) -> dict[str, Any]:
        return {**self.config_entry.data, **self.config_entry.options}

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        return self.async_show_menu(
            step_id="init",
            menu_options=[
                "user",
                "charger",
                "prices",
                "calendar",
                "solar",
                "preconditioning",
                "top_off",
            ],
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        return await self._async_save_step("user", ev_schema, user_input)

    async def async_step_charger(self, user_input: dict[str, Any] | None = None):
        return await self._async_save_step("charger", charger_schema, user_input)

    async def async_step_prices(self, user_input: dict[str, Any] | None = None):
        return await self._async_save_step("prices", prices_schema, user_input)

    async def async_step_calendar(self, user_input: dict[str, Any] | None = None):
        return await self._async_save_step("calendar", calendar_schema, user_input)

    async def async_step_solar(self, user_input: dict[str, Any] | None = None):
        return await self._async_save_step("solar", solar_schema, user_input)

    async def async_step_preconditioning(self, user_input: dict[str, Any] | None = None):
        return await self._async_save_step(
            "preconditioning", precondition_schema, user_input
        )

    async def async_step_top_off(self, user_input: dict[str, Any] | None = None):
        return await self._async_save_step("top_off", top_off_schema, user_input)

    async def _async_save_step(self, step_id: str, schema_fn, user_input):
        errors: dict[str, str] = {}
        current = self._current()
        if user_input is not None:
            cleaned = _clean(user_input)
            merged = {**current, **cleaned}
            # Persist cleared optional fields so they override the original entry data.
            for key in OPTIONAL_FIELDS_BY_STEP.get(step_id, ()):
                if key not in user_input or user_input.get(key) in ("", None):
                    merged[key] = ""
            for key, value in user_input.items():
                if value == "":
                    merged[key] = ""
            step_fields = {str(key) for key in schema_fn(current).schema}
            errors = validate_entities(
                self.hass,
                {key: merged[key] for key in step_fields if key in merged},
            )
            if step_id == "prices":
                errors.update(_boost_target_error(cleaned.get(CONF_BOOST_TARGET_SOC)))
            if not errors:
                if _duplicate_entry(
                    self.hass,
                    merged.get(CONF_SOC_SENSOR, ""),
                    merged.get(CONF_CHARGER_SWITCH, ""),
                    self.config_entry.entry_id,
                ):
                    errors["base"] = "already_configured"
                else:
                    unique = (
                        f"{merged.get(CONF_SOC_SENSOR, '')}|"
                        f"{merged.get(CONF_CHARGER_SWITCH, '')}"
                    )
                    if unique != "|":
                        self.hass.config_entries.async_update_entry(
                            self.config_entry, unique_id=unique
                        )
                    return self.async_create_entry(title="", data=merged)
        defaults = {**current, **(user_input or {})}
        return self.async_show_form(
            step_id=step_id, data_schema=schema_fn(defaults), errors=errors
        )
