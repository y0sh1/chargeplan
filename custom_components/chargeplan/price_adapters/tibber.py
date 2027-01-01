"""Tibber price adapter."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.core import State

from .base import (
    PriceAdapter,
    PriceSlot,
    as_float,
    finalize_slots,
    infer_slot_end,
    parse_datetime,
)


class TibberAdapter(PriceAdapter):
    """Parse Tibber today/tomorrow or forecast attributes."""

    name = "tibber"

    def parse(self, state: State | None, options: dict[str, Any] | None = None) -> list[PriceSlot]:
        """Parse hourly or quarter-hourly Tibber prices."""
        if state is None:
            return []
        items: list[Any] = []
        for key in ("forecast", "today", "tomorrow", "price_info"):
            value = state.attributes.get(key)
            if isinstance(value, list):
                items.extend(value)
            elif isinstance(value, dict):
                for nested_key in ("today", "tomorrow", "forecast"):
                    nested = value.get(nested_key)
                    if isinstance(nested, list):
                        items.extend(nested)
        if not items:
            return []

        parsed: list[tuple[Any, float, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            start = parse_datetime(
                item.get("startsAt")
                or item.get("start")
                or item.get("from")
                or item.get("time")
            )
            end = parse_datetime(item.get("end") or item.get("till") or item.get("to"))
            raw_price = item.get("total")
            if raw_price is None:
                raw_price = item.get("price")
            if raw_price is None:
                raw_price = item.get("energy")
            price = as_float(raw_price)
            if start is None or price is None:
                continue
            parsed.append((start, price, end))

        parsed.sort(key=lambda item: item[0])
        default = _default_duration(parsed)
        slots: list[PriceSlot] = []
        for index, (start, price, end) in enumerate(parsed):
            next_start = parsed[index + 1][0] if index + 1 < len(parsed) else None
            slot_end = end if end and end > start else infer_slot_end(start, next_start, default)
            slots.append(PriceSlot(start=start, end=slot_end, price_eur_per_kwh=price))
        return finalize_slots(slots)


def _default_duration(parsed: list[tuple[Any, float, Any]]) -> timedelta:
    """Infer Tibber slot length."""
    if len(parsed) >= 2:
        delta = parsed[1][0] - parsed[0][0]
        if delta > timedelta(0):
            return delta
    return timedelta(hours=1)
