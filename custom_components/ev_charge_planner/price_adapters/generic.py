"""Generic configurable price adapter."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.core import State

from ..const import (
    CONF_GENERIC_ATTRIBUTE,
    CONF_GENERIC_END_FIELD,
    CONF_GENERIC_PRICE_FIELD,
    CONF_GENERIC_PRICE_MULTIPLIER,
    CONF_GENERIC_START_FIELD,
    DEFAULT_GENERIC_PRICE_MULTIPLIER,
)
from .base import (
    PriceAdapter,
    PriceSlot,
    as_float,
    finalize_slots,
    infer_slot_end,
    nested_get,
    parse_datetime,
)


class GenericAdapter(PriceAdapter):
    """Parse any price sensor using user-configured field names."""

    name = "generic"

    def parse(self, state: State | None, options: dict[str, Any] | None = None) -> list[PriceSlot]:
        """Parse slots from a configurable attribute and field mapping."""
        if state is None:
            return []
        options = options or {}
        attribute = options.get(CONF_GENERIC_ATTRIBUTE) or "forecast"
        start_field = options.get(CONF_GENERIC_START_FIELD) or "start"
        end_field = options.get(CONF_GENERIC_END_FIELD) or "end"
        price_field = options.get(CONF_GENERIC_PRICE_FIELD) or "price"
        multiplier = as_float(options.get(CONF_GENERIC_PRICE_MULTIPLIER))
        if multiplier is None:
            multiplier = DEFAULT_GENERIC_PRICE_MULTIPLIER

        raw = state.attributes.get(attribute)
        if raw is None and attribute == "state":
            raw = state.state
        if not isinstance(raw, list):
            return []

        parsed: list[tuple[Any, Any, float]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            start = parse_datetime(nested_get(item, start_field) if "." in start_field else item.get(start_field))
            end = parse_datetime(nested_get(item, end_field) if "." in end_field else item.get(end_field))
            price_raw = nested_get(item, price_field) if "." in price_field else item.get(price_field)
            price = as_float(price_raw)
            if start is None or price is None:
                continue
            parsed.append((start, end, price * multiplier))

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
        return finalize_slots(slots)
