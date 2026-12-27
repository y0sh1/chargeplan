"""Zonneplan price adapter."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.core import State

from ..const import ZONNEPLAN_PRICE_SCALE
from .base import (
    PriceAdapter,
    PriceSlot,
    as_float,
    finalize_slots,
    infer_slot_end,
    parse_datetime,
)


class ZonneplanAdapter(PriceAdapter):
    """Parse Zonneplan forecast attributes."""

    name = "zonneplan"

    def parse(self, state: State | None, options: dict[str, Any] | None = None) -> list[PriceSlot]:
        """Parse 15-minute or 60-minute Zonneplan forecast slots."""
        if state is None:
            return []
        forecast = state.attributes.get("forecast")
        if not isinstance(forecast, list) or not forecast:
            return []

        parsed: list[tuple[Any, Any, float]] = []
        for item in forecast:
            if not isinstance(item, dict):
                continue
            start = parse_datetime(
                item.get("datetime")
                or item.get("start")
                or item.get("from")
                or item.get("start_date")
            )
            end = parse_datetime(item.get("end_date") or item.get("end") or item.get("to"))
            price = _extract_price(item)
            if start is None or price is None:
                continue
            parsed.append((start, end, price))

        parsed.sort(key=lambda item: item[0])
        default = _default_duration(parsed)
        slots: list[PriceSlot] = []
        for index, (start, explicit_end, price) in enumerate(parsed):
            next_start = parsed[index + 1][0] if index + 1 < len(parsed) else None
            end = (
                explicit_end
                if explicit_end is not None and explicit_end > start
                else infer_slot_end(start, next_start, default)
            )
            slots.append(PriceSlot(start=start, end=end, price_eur_per_kwh=price))
        return finalize_slots(slots)


def _extract_price(item: dict[str, Any]) -> float | None:
    """Return €/kWh from a Zonneplan forecast item."""
    included = item.get("price_tax_included")
    amount = None
    if isinstance(included, dict):
        amount = as_float(included.get("amount"))
    elif included is not None:
        amount = as_float(included)
    if amount is None:
        amount = as_float(item.get("electricity_price") or item.get("price"))
        if amount is None:
            return None
        # Already a euro price if the magnitude is small.
        if abs(amount) < 100:
            return amount
    return amount / ZONNEPLAN_PRICE_SCALE


def _default_duration(parsed: list[tuple[Any, Any, float]]) -> timedelta:
    """Infer 15-minute or 60-minute slot length from consecutive starts."""
    if len(parsed) >= 2:
        delta = parsed[1][0] - parsed[0][0]
        if timedelta(minutes=10) <= delta <= timedelta(minutes=20):
            return timedelta(minutes=15)
        if timedelta(minutes=50) <= delta <= timedelta(minutes=70):
            return timedelta(minutes=60)
        if delta > timedelta(0):
            return delta
    return timedelta(minutes=60)
