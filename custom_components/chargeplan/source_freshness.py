"""Central source freshness: FRESH, STALE with expiry, or MISSING."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any


class Freshness(StrEnum):
    """How trustworthy a source reading is."""

    FRESH = "fresh"
    STALE = "stale"
    MISSING = "missing"


@dataclass(slots=True)
class SourceReading:
    """One observed source value and its freshness."""

    freshness: Freshness
    value: Any
    updated_at: datetime | None = None
    stale_since: datetime | None = None

    @property
    def usable(self) -> bool:
        """Return True when a last or current value can still be used."""
        return self.freshness is not Freshness.MISSING and self.value is not None

    @property
    def fresh(self) -> bool:
        return self.freshness is Freshness.FRESH


class SourceTracker:
    """Keep the last fresh value until the source-specific expiry elapses."""

    def __init__(self, expiry: timedelta | None) -> None:
        self.expiry = expiry
        self.last_value: Any = None
        self.last_fresh_at: datetime | None = None
        self.stale_since: datetime | None = None
        self.seen_fresh = False

    def observe(self, value: Any, now: datetime, *, missing: bool) -> SourceReading:
        """Record a new observation and return the current reading."""
        if not missing and value is not None:
            self.last_value = value
            self.last_fresh_at = now
            self.stale_since = None
            self.seen_fresh = True
            return SourceReading(Freshness.FRESH, value, now, None)
        if self.last_value is None:
            if self.stale_since is None:
                self.stale_since = now
            return SourceReading(Freshness.MISSING, None, None, self.stale_since)
        if self.stale_since is None:
            self.stale_since = now
        if self.expiry is not None and now - self.stale_since >= self.expiry:
            return SourceReading(
                Freshness.MISSING, None, self.last_fresh_at, self.stale_since
            )
        return SourceReading(
            Freshness.STALE, self.last_value, self.last_fresh_at, self.stale_since
        )


P1_EXPIRY = timedelta(minutes=5)
PRESENCE_EXPIRY = timedelta(minutes=15)
PRICE_EXPIRY = timedelta(hours=6)
SOC_EXPIRY = timedelta(hours=2)
CHARGER_EXPIRY = timedelta(minutes=15)
