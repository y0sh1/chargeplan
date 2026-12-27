"""Tests for price adapters."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from custom_components.ev_charge_planner.price_adapters import detect_adapter, parse_prices
from custom_components.ev_charge_planner.price_adapters.base import parse_datetime
from custom_components.ev_charge_planner.price_adapters.generic import GenericAdapter
from custom_components.ev_charge_planner.price_adapters.nordpool import NordPoolAdapter
from custom_components.ev_charge_planner.price_adapters.tibber import TibberAdapter
from custom_components.ev_charge_planner.price_adapters.zonneplan import ZonneplanAdapter
from homeassistant.core import State
from homeassistant.util import dt as dt_util

TZ = timezone(timedelta(hours=1))
START = datetime(2026, 6, 1, 0, 0, tzinfo=TZ)


def test_zonneplan_15_and_60_minute_scaling() -> None:
    hourly = State(
        "sensor.zonneplan",
        "0.2",
        {
            "forecast": [
                {
                    "datetime": START.isoformat(),
                    "price_tax_included": {"amount": 2500000},
                },
                {
                    "datetime": (START + timedelta(hours=1)).isoformat(),
                    "price_tax_included": {"amount": -500000},
                },
            ]
        },
    )
    slots = ZonneplanAdapter().parse(hourly)
    assert len(slots) == 2
    assert slots[0].price_eur_per_kwh == 0.25
    assert slots[1].price_eur_per_kwh == -0.05
    assert slots[0].end - slots[0].start == timedelta(hours=1)

    quarter = State(
        "sensor.zonneplan",
        "0.2",
        {
            "forecast": [
                {
                    "datetime": (START + timedelta(minutes=15 * i)).isoformat(),
                    "price_tax_included": {"amount": 1000000 + i},
                }
                for i in range(4)
            ]
        },
    )
    qslots = ZonneplanAdapter().parse(quarter)
    assert len(qslots) == 4
    assert qslots[0].end - qslots[0].start == timedelta(minutes=15)
    assert qslots[0].price_eur_per_kwh == 0.1


def test_parse_datetime_accepts_datetime_objects_and_iso_strings() -> None:
    amsterdam = ZoneInfo("Europe/Amsterdam")
    aware = datetime(2026, 12, 26, 21, 0, tzinfo=amsterdam)
    parsed_object = parse_datetime(aware)
    parsed_iso = parse_datetime(aware.isoformat())
    assert parsed_object == parsed_iso == dt_util.as_utc(aware)
    assert parse_datetime(None) is None


def test_zonneplan_live_start_date_end_date_forecast() -> None:
    amsterdam = ZoneInfo("Europe/Amsterdam")
    first_start = datetime(2026, 12, 26, 21, 0, tzinfo=amsterdam)
    second_start = datetime(2026, 12, 26, 21, 15, tzinfo=amsterdam)
    third_start = datetime(2026, 12, 26, 21, 30, tzinfo=amsterdam)

    live_objects = State(
        "sensor.zonneplan_current_quarter_hourly_electricity_tariff",
        "0.19",
        {
            "forecast": [
                {
                    "start_date": first_start,
                    "end_date": second_start,
                    "price_tax_included": {"amount": 1896770},
                },
                {
                    "start_date": second_start,
                    "end_date": third_start,
                    "price_tax_included": {"amount": 1500000},
                },
            ]
        },
    )
    object_slots = ZonneplanAdapter().parse(live_objects)
    assert len(object_slots) == 2
    assert object_slots[0].start == dt_util.as_utc(first_start)
    assert object_slots[0].end == dt_util.as_utc(second_start)
    assert object_slots[0].end - object_slots[0].start == timedelta(minutes=15)
    assert object_slots[0].price_eur_per_kwh == 0.189677
    assert object_slots[1].price_eur_per_kwh == 0.15

    live_iso = State(
        "sensor.zonneplan_current_quarter_hourly_electricity_tariff",
        "0.19",
        {
            "forecast": [
                {
                    "start_date": first_start.isoformat(),
                    "end_date": second_start.isoformat(),
                    "price_tax_included": {"amount": 1896770},
                },
                {
                    "start_date": second_start.isoformat(),
                    "end_date": third_start.isoformat(),
                    "price_tax_included": {"amount": 1500000},
                },
            ]
        },
    )
    iso_slots = ZonneplanAdapter().parse(live_iso)
    assert [(slot.start, slot.end, slot.price_eur_per_kwh) for slot in iso_slots] == [
        (slot.start, slot.end, slot.price_eur_per_kwh) for slot in object_slots
    ]


def test_tibber_today_tomorrow() -> None:
    state = State(
        "sensor.tibber",
        "0.2",
        {
            "today": [
                {"startsAt": START.isoformat(), "total": 0.21},
                {"startsAt": (START + timedelta(hours=1)).isoformat(), "total": 0.11},
            ],
            "tomorrow": [
                {"startsAt": (START + timedelta(days=1)).isoformat(), "total": 0.09},
            ],
        },
    )
    slots = TibberAdapter().parse(state)
    assert [slot.price_eur_per_kwh for slot in slots] == [0.21, 0.11, 0.09]
    assert detect_adapter(state) == "tibber"


def test_nordpool_raw_and_list() -> None:
    raw = State(
        "sensor.nordpool",
        "80",
        {
            "unit_of_measurement": "EUR/MWh",
            "raw_today": [
                {
                    "start": START.isoformat(),
                    "end": (START + timedelta(hours=1)).isoformat(),
                    "value": 80,
                },
                {
                    "start": (START + timedelta(hours=1)).isoformat(),
                    "end": (START + timedelta(hours=2)).isoformat(),
                    "value": -10,
                },
            ],
        },
    )
    slots = NordPoolAdapter().parse(raw)
    assert slots[0].price_eur_per_kwh == 0.08
    assert slots[1].price_eur_per_kwh == -0.01

    listed = State(
        "sensor.nordpool",
        "0.1",
        {"prices_today": [0.10, 0.20], "prices_tomorrow": [0.05]},
    )
    listed_slots = NordPoolAdapter().parse(listed)
    assert len(listed_slots) == 3


def test_generic_adapter_multiplier_and_missing() -> None:
    state = State(
        "sensor.custom",
        "0",
        {
            "prices": [
                {"from": START.isoformat(), "to": (START + timedelta(hours=1)).isoformat(), "amount": 25},
            ]
        },
    )
    slots = GenericAdapter().parse(
        state,
        {
            "generic_attribute": "prices",
            "generic_start_field": "from",
            "generic_end_field": "to",
            "generic_price_field": "amount",
            "generic_price_multiplier": 0.01,
        },
    )
    assert slots[0].price_eur_per_kwh == 0.25
    assert GenericAdapter().parse(None) == []
    assert ZonneplanAdapter().parse(State("sensor.z", "0", {})) == []


def test_nordpool_detected_before_tibber_today_lists() -> None:
    state = State(
        "sensor.nordpool",
        "80",
        {
            "today": [80.0, 70.0],
            "tomorrow": [60.0],
            "raw_today": [
                {
                    "start": START.isoformat(),
                    "end": (START + timedelta(hours=1)).isoformat(),
                    "value": 80,
                }
            ],
        },
    )
    assert detect_adapter(state) == "nordpool"


def test_parse_prices_automatic_and_coverage() -> None:
    state = State(
        "sensor.zonneplan_current",
        "0.2",
        {
            "forecast": [
                {
                    "datetime": START.isoformat(),
                    "price_tax_included": {"amount": 2000000},
                }
            ]
        },
    )
    slots, name = parse_prices(state, {"price_adapter": "automatic"})
    assert name == "zonneplan"
    adapter = ZonneplanAdapter()
    assert adapter.covers_range(slots, slots[0].start, slots[0].end)
    assert not adapter.covers_range([], slots[0].start, slots[0].end)
