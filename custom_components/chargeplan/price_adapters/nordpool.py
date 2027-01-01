"""Nord Pool / ENTSO-e price adapter."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import State
from homeassistant.util import dt as dt_util

from .base import (
    PriceAdapter,
    PriceSlot,
    as_float,
    finalize_slots,
    infer_slot_end,
    parse_datetime,
)


class NordPoolAdapter(PriceAdapter):
    """Parse Nord Pool and ENTSO-e price attributes."""

    name = "nordpool"

    def parse(self, state: State | None, options: dict[str, Any] | None = None) -> list[PriceSlot]:
        """Parse raw or list-style Nord Pool / ENTSO-e prices."""
        if state is None:
            return []
        slots: list[PriceSlot] = []
        scale = _unit_scale(state)
        slots.extend(_parse_raw(state.attributes.get("raw_today"), scale))
        slots.extend(_parse_raw(state.attributes.get("raw_tomorrow"), scale))
        if not slots:
            unit = str(state.attributes.get("unit_of_measurement") or state.attributes.get("unit") or "")
            currency_scale = 0.001 if "mwh" in unit.lower() or (not unit and _looks_like_mwh(state)) else 1.0
            today = dt_util.now().replace(hour=0, minute=0, second=0, microsecond=0)
            slots.extend(
                _parse_price_list(state.attributes.get("prices_today"), today, currency_scale)
            )
            slots.extend(
                _parse_price_list(
                    state.attributes.get("prices_tomorrow"),
                    today + timedelta(days=1),
                    currency_scale,
                )
            )
        if not slots:
            slots.extend(_parse_raw(state.attributes.get("prices"), scale))
        return finalize_slots(slots)


def _unit_scale(state: State) -> float:
    """Return the multiplier that converts the sensor unit to price per kWh."""
    unit = str(
        state.attributes.get("unit_of_measurement") or state.attributes.get("unit") or ""
    ).lower()
    if "mwh" in unit:
        return 0.001
    return 1.0


def _looks_like_mwh(state: State) -> bool:
    """Heuristic: Nord Pool values are often published in EUR/MWh."""
    for key in ("average", "current_price", "max"):
        value = as_float(state.attributes.get(key))
        if value is not None and abs(value) > 5:
            return True
    current = as_float(state.state)
    return current is not None and abs(current) > 5


def _parse_raw(raw: Any, scale: float = 1.0) -> list[PriceSlot]:
    """Parse a list of dicts with start/end/value."""
    if not isinstance(raw, list):
        return []
    parsed: list[tuple[datetime, datetime | None, float]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        start = parse_datetime(item.get("start") or item.get("from") or item.get("time"))
        end = parse_datetime(item.get("end") or item.get("till") or item.get("to"))
        raw_price = item.get("value")
        if raw_price is None:
            raw_price = item.get("price")
        if raw_price is None:
            raw_price = item.get("amount")
        price = as_float(raw_price)
        if start is None or price is None:
            continue
        price = price * scale
        parsed.append((start, end, price))
    parsed.sort(key=lambda item: item[0])
    default = timedelta(hours=1)
    if len(parsed) >= 2:
        delta = parsed[1][0] - parsed[0][0]
        if delta > timedelta(0):
            default = delta
    slots: list[PriceSlot] = []
    for index, (start, end, price) in enumerate(parsed):
        next_start = parsed[index + 1][0] if index + 1 < len(parsed) else None
        slot_end = end if end and end > start else infer_slot_end(start, next_start, default)
        slots.append(PriceSlot(start=start, end=slot_end, price_eur_per_kwh=price))
    return slots


def _parse_price_list(values: Any, day_start: datetime, scale: float) -> list[PriceSlot]:
    """Parse a plain list of hourly or quarter-hourly prices."""
    if not isinstance(values, list) or not values:
        return []
    numeric = [as_float(item.get("value") if isinstance(item, dict) else item) for item in values]
    prices = [price for price in numeric if price is not None]
    if not prices:
        return []
    slot_count = len(prices)
    duration = timedelta(minutes=15) if slot_count > 30 else timedelta(hours=1)
    start = day_start if day_start.tzinfo else day_start.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE)
    start = dt_util.as_utc(start)
    slots: list[PriceSlot] = []
    for index, price in enumerate(prices):
        slot_start = start + duration * index
        adjusted = price * scale
        if scale == 1.0 and abs(price) > 5:
            adjusted = price / 1000.0
        slots.append(
            PriceSlot(
                start=slot_start,
                end=slot_start + duration,
                price_eur_per_kwh=adjusted,
            )
        )
    return slots
