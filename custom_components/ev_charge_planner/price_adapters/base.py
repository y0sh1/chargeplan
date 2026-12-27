"""Base types and helpers for price adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import State
from homeassistant.util import dt as dt_util


@dataclass(frozen=True, slots=True)
class PriceSlot:
    """Normalized electricity price slot."""

    start: datetime
    end: datetime
    price_eur_per_kwh: float

    @property
    def duration(self) -> timedelta:
        """Return the slot duration."""
        return self.end - self.start

    def as_dict(self) -> dict[str, Any]:
        """Serialize the slot for entity attributes and diagnostics."""
        return {
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "price_eur_per_kwh": self.price_eur_per_kwh,
        }


def parse_datetime(value: Any) -> datetime | None:
    """Parse a timezone-aware datetime from common price payload values."""
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = dt_util.parse_datetime(str(value))
        if parsed is None:
            date_value = dt_util.parse_date(str(value))
            if date_value is None:
                return None
            parsed = datetime.combine(date_value, datetime.min.time())
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE)
    return dt_util.as_utc(parsed)


def as_float(value: Any) -> float | None:
    """Convert a value to float when possible."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def nested_get(data: Any, path: str) -> Any:
    """Read a dotted path from nested dictionaries."""
    current = data
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def finalize_slots(slots: list[PriceSlot]) -> list[PriceSlot]:
    """Drop invalid slots and return them sorted by start time."""
    valid = [
        slot
        for slot in slots
        if slot.start is not None
        and slot.end is not None
        and slot.end > slot.start
        and slot.price_eur_per_kwh is not None
    ]
    valid.sort(key=lambda slot: slot.start)
    return valid


def infer_slot_end(
    start: datetime, next_start: datetime | None, default: timedelta
) -> datetime:
    """Infer a slot end from the next start or a default duration."""
    if next_start is not None and next_start > start:
        return next_start
    return start + default


class PriceAdapter(ABC):
    """Convert a Home Assistant price sensor into normalized slots."""

    name: str

    @abstractmethod
    def parse(self, state: State | None, options: dict[str, Any] | None = None) -> list[PriceSlot]:
        """Return normalized price slots from a sensor state."""

    def covers_range(self, slots: list[PriceSlot], start: datetime, end: datetime) -> bool:
        """Return True when slots cover the half-open interval [start, end)."""
        if not slots or end <= start:
            return False
        cursor = start
        for slot in slots:
            if slot.end <= cursor:
                continue
            if slot.start > cursor:
                return False
            cursor = max(cursor, slot.end)
            if cursor >= end:
                return True
        return cursor >= end

    def current_slot(self, slots: list[PriceSlot], now: datetime) -> PriceSlot | None:
        """Return the slot that contains now, if any."""
        for slot in slots:
            if slot.start <= now < slot.end:
                return slot
        return None
