"""Constants for the ChargePlan integration."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "chargeplan"
PLATFORMS = ["switch", "sensor", "binary_sensor", "number", "button"]

# Config / options keys
CONF_CAR_NAME = "car_name"
CONF_SOC_SENSOR = "soc_sensor"
CONF_BATTERY_CAPACITY = "battery_capacity_kwh"
CONF_LOCATION_ENTITY = "location_entity"
CONF_HOME_ZONE = "home_zone"
CONF_CONNECTION_SENSOR = "connection_sensor"
CONF_CONNECTED_STATES = "connected_states"
CONF_CAR_CHARGE_LIMIT_ENTITY = "car_charge_limit_entity"
CONF_CAR_CHARGE_TIMER_ENTITY = "car_charge_timer_entity"

CONF_CHARGER_SWITCH = "charger_switch"
CONF_CHARGER_POWER_SENSOR = "charger_power_sensor"
CONF_CHARGER_CURRENT_ENTITY = "charger_current_entity"
CONF_PHASES = "phases"
CONF_VOLTAGE = "voltage"
CONF_CHARGING_EFFICIENCY = "charging_efficiency"
CONF_PHASE_MODE_ENTITY = "phase_mode_entity"
CONF_PHASE_1_VALUE = "phase_1_value"
CONF_PHASE_3_VALUE = "phase_3_value"
CONF_STOP_MANUAL_CHARGING = "stop_manual_charging"

CONF_PRICE_SENSOR = "price_sensor"
CONF_PRICE_ADAPTER = "price_adapter"
CONF_GENERIC_ATTRIBUTE = "generic_attribute"
CONF_GENERIC_START_FIELD = "generic_start_field"
CONF_GENERIC_END_FIELD = "generic_end_field"
CONF_GENERIC_PRICE_FIELD = "generic_price_field"
CONF_GENERIC_PRICE_MULTIPLIER = "generic_price_multiplier"
CONF_NEGATIVE_PRICE_CAP_SOC = "negative_price_cap_soc"
CONF_FAILSAFE_SAFETY_WINDOW_HOURS = "failsafe_safety_window_hours"
CONF_BOOST_TARGET_SOC = "boost_target_soc"

CONF_CALENDAR_ENTITY = "calendar_entity"
CONF_CALENDAR_KEYWORD = "calendar_keyword"
CONF_LOOKAHEAD_DAYS = "lookahead_days"
CONF_ALL_DAY_DEADLINE_TIME = "all_day_deadline_time"
CONF_FALLBACK_BEHAVIOR = "fallback_behavior"
CONF_FALLBACK_MIN_SOC = "fallback_min_soc"
CONF_CALENDAR_REFRESH_MINUTES = "calendar_refresh_minutes"

CONF_P1_NET_POWER_SENSOR = "p1_net_power_sensor"
CONF_P1_IMPORT_POWER_SENSOR = "p1_import_power_sensor"
CONF_P1_EXPORT_POWER_SENSOR = "p1_export_power_sensor"
CONF_PV_POWER_SENSOR = "pv_power_sensor"
CONF_SOLAR_START_THRESHOLD_W = "solar_start_threshold_w"
CONF_SOLAR_STOP_THRESHOLD_W = "solar_stop_threshold_w"
CONF_SOLAR_MIN_ON_SECONDS = "solar_min_on_seconds"
CONF_SOLAR_MIN_OFF_SECONDS = "solar_min_off_seconds"
CONF_SOLAR_SMOOTHING_SAMPLES = "solar_smoothing_samples"
CONF_PHASE_SWITCH_COOLDOWN_SECONDS = "phase_switch_cooldown_seconds"

CONF_PRECONDITION_ENTITY = "precondition_entity"
CONF_PRECONDITION_LEAD_MINUTES = "precondition_lead_minutes"
CONF_PRECONDITION_KEYWORD = "precondition_keyword"
CONF_PRECONDITION_HVAC_MODE = "precondition_hvac_mode"
CONF_PRECONDITION_MAX_MINUTES = "precondition_max_minutes"
CONF_COMMAND_CONFIRMATION_MINUTES = "command_confirmation_minutes"
CONF_TOP_OFF_HOLD_SOC = "top_off_hold_soc"
CONF_TOP_OFF_READY_BEFORE_MINUTES = "top_off_ready_before_minutes"
CONF_TOP_OFF_BUFFER_MINUTES = "top_off_buffer_minutes"
CONF_TOP_OFF_MIN_LEAD_MINUTES = "top_off_min_lead_minutes"
CONF_TOP_OFF_TAPER_START_SOC = "top_off_taper_start_soc"
CONF_TOP_OFF_TAPER_POWER_FACTOR = "top_off_taper_power_factor"
CONF_LAST_NOTIFIED_FEATURE = "last_notified_feature"
FEATURE_DELAYED_TOP_OFF = "delayed_top_off"
ISSUE_DELAYED_TOP_OFF = "delayed_top_off_available"

# Defaults
DEFAULT_HOME_ZONE = "zone.home"
DEFAULT_CHARGING_EFFICIENCY = 0.90
DEFAULT_VOLTAGE = 230
DEFAULT_PHASES = 3
DEFAULT_STOP_MANUAL_CHARGING = True
DEFAULT_PRECONDITION_LEAD_MINUTES = 20
DEFAULT_PRECONDITION_HVAC_MODE = "turn_on"
DEFAULT_PRECONDITION_MAX_MINUTES = 35
DEFAULT_COMMAND_CONFIRMATION_MINUTES = 10
DEFAULT_TOP_OFF_HOLD_SOC = 80
DEFAULT_TOP_OFF_READY_BEFORE_MINUTES = 30
DEFAULT_TOP_OFF_MIN_LEAD_MINUTES = 45
DEFAULT_TOP_OFF_TAPER_START_SOC = 90
DEFAULT_TOP_OFF_TAPER_POWER_FACTOR = 0.5
DEFAULT_FAILSAFE_SAFETY_WINDOW_HOURS = 6
DEFAULT_LOOKAHEAD_DAYS = 7
DEFAULT_ALL_DAY_DEADLINE_TIME = "08:00:00"
DEFAULT_FALLBACK_BEHAVIOR = "idle"
DEFAULT_FALLBACK_MIN_SOC = 50
DEFAULT_CALENDAR_REFRESH_MINUTES = 15
DEFAULT_NEGATIVE_PRICE_CAP_SOC = 100
DEFAULT_MAX_CURRENT = 16
DEFAULT_MIN_CURRENT = 6
# While charging, a power reading below this fraction of min_current * voltage *
# active phases is treated as missing. 0.8 leaves room for meter error.
POWER_PLAUSIBILITY_TOLERANCE = 0.8
DEFAULT_SOLAR_START_THRESHOLD_W = 1400
DEFAULT_SOLAR_STOP_THRESHOLD_W = 1200
DEFAULT_SOLAR_MIN_ON_SECONDS = 60
DEFAULT_SOLAR_MIN_OFF_SECONDS = 60
DEFAULT_SOLAR_SMOOTHING_SAMPLES = 3
DEFAULT_PHASE_SWITCH_COOLDOWN_SECONDS = 300
DEFAULT_PRICE_ADAPTER = "automatic"
DEFAULT_GENERIC_PRICE_MULTIPLIER = 1.0
DEFAULT_CONNECTED_STATES = "connected,charging,waiting"

# Charging modes
MODE_IDLE = "idle"
MODE_AWAY = "away"
MODE_UNPLUGGED = "unplugged"
MODE_DYNAMIC_PLANNED = "dynamic_planned"
MODE_SOLAR_SURPLUS = "solar_surplus"
MODE_NEGATIVE_PRICE = "negative_price"
MODE_TARGET_REACHED = "target_reached"
MODE_CHARGER_CONFLICT = "charger_conflict"
MODE_BOOST = "boost"
MODE_FAILSAFE = "failsafe"
MODE_PRECONDITIONING = "preconditioning"
MODE_HOLDING = "holding"
MODE_TOP_OFF = "top_off"

CHARGING_MODES = [
    MODE_IDLE,
    MODE_AWAY,
    MODE_UNPLUGGED,
    MODE_DYNAMIC_PLANNED,
    MODE_SOLAR_SURPLUS,
    MODE_NEGATIVE_PRICE,
    MODE_TARGET_REACHED,
    MODE_CHARGER_CONFLICT,
    MODE_BOOST,
    MODE_FAILSAFE,
    MODE_PRECONDITIONING,
    MODE_HOLDING,
    MODE_TOP_OFF,
]

# Fallback behaviors
FALLBACK_IDLE = "idle"
FALLBACK_MINIMUM_SOC = "minimum_soc"
FALLBACK_NEGATIVE_PRICE_ONLY = "negative_price_only"
FALLBACK_BEHAVIORS = [
    FALLBACK_IDLE,
    FALLBACK_MINIMUM_SOC,
    FALLBACK_NEGATIVE_PRICE_ONLY,
]

# Price adapters
ADAPTER_AUTOMATIC = "automatic"
ADAPTER_ZONNEPLAN = "zonneplan"
ADAPTER_TIBBER = "tibber"
ADAPTER_NORDPOOL = "nordpool"
ADAPTER_GENERIC = "generic"
PRICE_ADAPTERS = [
    ADAPTER_AUTOMATIC,
    ADAPTER_ZONNEPLAN,
    ADAPTER_TIBBER,
    ADAPTER_NORDPOOL,
    ADAPTER_GENERIC,
]

# Fail-safe reasons
FAILSAFE_INSUFFICIENT_TIME = "insufficient_time"
FAILSAFE_MISSING_PRICES = "missing_prices"

# Charge limit warning reasons
CHARGE_LIMIT_READ_ONLY = "read_only"
CHARGE_LIMIT_AUTO_RAISE_DISABLED = "auto_raise_disabled"
CHARGE_LIMIT_ABOVE_MAX = "above_max"
CHARGE_LIMIT_SERVICE_FAILED = "service_failed"

# hass.data keys
DATA_CHARGERS = "chargers"

UPDATE_INTERVAL = timedelta(minutes=1)
ZONNEPLAN_PRICE_SCALE = 1e7
