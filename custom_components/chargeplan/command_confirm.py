"""Bounded confirm-and-retry tracking for commands sent to other entities."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

MAX_COMMAND_SENDS = 3


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return dt_util.as_utc(value).isoformat()


def _parse(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    return dt_util.parse_datetime(str(value))


@dataclass(frozen=True, slots=True)
class IntentIdentity:
    """Identity of one command intent.

    Any change of entity, requested value, or reason starts a fresh tracker.
    """

    entity_id: str
    requested: str
    reason: str

    def key(self) -> str:
        """Return a stable string key for persistence and comparison."""
        return f"{self.entity_id}|{self.requested}|{self.reason}"


@dataclass
class ConfirmTracker:
    """Track one command intent until it is confirmed, overridden, or given up."""

    attempts: int = 0
    last_sent_at: datetime | None = None
    seen: bool = False
    override: bool = False
    gave_up: bool = False
    warning_logged: bool = False
    handled: bool = False
    identity: str | None = None

    def reset(self) -> None:
        self.attempts = 0
        self.last_sent_at = None
        self.seen = False
        self.override = False
        self.gave_up = False
        self.warning_logged = False
        self.handled = False
        self.identity = None

    def bind(self, identity: IntentIdentity | str) -> bool:
        """Start a fresh tracker when the intent identity changes.

        Return True when a new intent started.
        """
        key = identity.key() if isinstance(identity, IntentIdentity) else str(identity)
        if self.identity is None:
            # Storage from before identity was persisted: adopt the current
            # intent. A stored identity that differs is handled below.
            self.identity = key
            return False
        if self.identity == key:
            return False
        self.reset()
        self.identity = key
        return True

    def mark_handled(self) -> None:
        """Record that this intent is already satisfied without a send.

        Used when the entity was already in the requested state. ChargePlan
        must not send later if the user then changes that state.
        """
        self.handled = True

    def observe(self, in_requested_state: bool) -> None:
        """Record confirmation only after a command has been sent."""
        if self.attempts <= 0:
            return
        if in_requested_state:
            self.seen = True
            return
        if self.seen:
            self.override = True

    def should_send(self, now: datetime, grace: timedelta) -> bool:
        """Return True when a first send or a spaced retry is allowed."""
        if self.override or self.gave_up or self.seen:
            return False
        if self.handled and self.attempts <= 0:
            return False
        if self.attempts <= 0:
            return True
        if self.attempts >= MAX_COMMAND_SENDS:
            return False
        if self.last_sent_at is None:
            return True
        return dt_util.as_utc(now) - dt_util.as_utc(self.last_sent_at) >= grace

    def record_send(self, now: datetime) -> None:
        """Count a service call, including a call that raised an error."""
        self.attempts += 1
        self.last_sent_at = now
        self.handled = True

    def exhausted_without_confirm(self, now: datetime, grace: timedelta) -> bool:
        """Return True after the last allowed send also failed to confirm."""
        if self.override or self.seen or self.gave_up:
            return False
        if self.attempts < MAX_COMMAND_SENDS or self.last_sent_at is None:
            return False
        if dt_util.as_utc(now) - dt_util.as_utc(self.last_sent_at) < grace:
            return False
        self.gave_up = True
        return True

    def as_dict(self) -> dict[str, Any]:
        return {
            "attempts": self.attempts,
            "last_sent_at": _iso(self.last_sent_at),
            "seen": self.seen,
            "override": self.override,
            "gave_up": self.gave_up,
            "handled": self.handled,
            "identity": self.identity,
        }

    def load_dict(self, data: dict[str, Any] | None) -> None:
        payload = data or {}
        self.attempts = int(payload.get("attempts") or 0)
        self.last_sent_at = _parse(payload.get("last_sent_at"))
        self.seen = bool(payload.get("seen"))
        self.override = bool(payload.get("override"))
        self.gave_up = bool(payload.get("gave_up"))
        self.handled = bool(payload.get("handled")) or self.attempts > 0
        identity = payload.get("identity")
        self.identity = str(identity) if identity else None
        self.warning_logged = self.gave_up


def grace_period(minutes: int | float | None) -> timedelta:
    """Return the confirmation grace period, clamped to the allowed range."""
    try:
        value = int(minutes) if minutes is not None else 10
    except (TypeError, ValueError):
        value = 10
    return timedelta(minutes=max(2, min(30, value)))
