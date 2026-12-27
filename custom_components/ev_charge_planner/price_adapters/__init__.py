"""Price adapter registry and automatic detection."""

from __future__ import annotations

from typing import Any

from homeassistant.core import State

from ..const import (
    ADAPTER_AUTOMATIC,
    ADAPTER_GENERIC,
    ADAPTER_NORDPOOL,
    ADAPTER_TIBBER,
    ADAPTER_ZONNEPLAN,
    CONF_PRICE_ADAPTER,
)
from .base import PriceAdapter, PriceSlot
from .generic import GenericAdapter
from .nordpool import NordPoolAdapter
from .tibber import TibberAdapter
from .zonneplan import ZonneplanAdapter

ADAPTERS: dict[str, PriceAdapter] = {
    ADAPTER_ZONNEPLAN: ZonneplanAdapter(),
    ADAPTER_TIBBER: TibberAdapter(),
    ADAPTER_NORDPOOL: NordPoolAdapter(),
    ADAPTER_GENERIC: GenericAdapter(),
}


def detect_adapter(state: State | None) -> str:
    """Detect the price adapter from sensor attributes."""
    if state is None:
        return ADAPTER_GENERIC
    attrs = state.attributes
    forecast = attrs.get("forecast")
    if isinstance(forecast, list) and forecast:
        first = forecast[0] if isinstance(forecast[0], dict) else {}
        if "price_tax_included" in first or "electricity_price" in first:
            return ADAPTER_ZONNEPLAN
        if "startsAt" in first or "total" in first:
            return ADAPTER_TIBBER
    if any(key in attrs for key in ("raw_today", "raw_tomorrow", "prices_today", "prices_tomorrow")):
        return ADAPTER_NORDPOOL
    if any(key in attrs for key in ("today", "tomorrow")):
        return ADAPTER_TIBBER
    entity_id = (state.entity_id or "").lower()
    if "zonneplan" in entity_id:
        return ADAPTER_ZONNEPLAN
    if "tibber" in entity_id:
        return ADAPTER_TIBBER
    if "nordpool" in entity_id or "nord_pool" in entity_id or "entso" in entity_id:
        return ADAPTER_NORDPOOL
    return ADAPTER_GENERIC


def get_adapter(name: str | None, state: State | None = None) -> PriceAdapter:
    """Return the selected or automatically detected adapter."""
    selected = name or ADAPTER_AUTOMATIC
    if selected == ADAPTER_AUTOMATIC:
        selected = detect_adapter(state)
    return ADAPTERS.get(selected, ADAPTERS[ADAPTER_GENERIC])


def parse_prices(
    state: State | None,
    options: dict[str, Any] | None = None,
) -> tuple[list[PriceSlot], str]:
    """Parse prices and return slots plus the adapter name used."""
    options = options or {}
    adapter = get_adapter(options.get(CONF_PRICE_ADAPTER), state)
    return adapter.parse(state, options), adapter.name


__all__ = [
    "ADAPTERS",
    "PriceAdapter",
    "PriceSlot",
    "detect_adapter",
    "get_adapter",
    "parse_prices",
]
