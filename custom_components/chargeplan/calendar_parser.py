"""Calendar event selection and charging-target parsing."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .const import (
    CONF_ALL_DAY_DEADLINE_TIME,
    CONF_CALENDAR_ENTITY,
    CONF_CALENDAR_KEYWORD,
    CONF_FALLBACK_BEHAVIOR,
    CONF_LOOKAHEAD_DAYS,
    CONF_PRECONDITION_KEYWORD,
    DEFAULT_ALL_DAY_DEADLINE_TIME,
    DEFAULT_FALLBACK_BEHAVIOR,
    DEFAULT_LOOKAHEAD_DAYS,
    FALLBACK_IDLE,
)

_LOGGER = logging.getLogger(__name__)
_PERCENT_RE = re.compile(r"(?<!\d)(\d{1,3})\s*%")
_WARNED_IGNORED_EVENTS: set[str] = set()
_WARNED_CALENDAR_FETCH: set[str] = set()


@dataclass(slots=True)
class CalendarTarget:
    """Next charging target derived from the calendar or fallback rules."""

    target_soc: float | None
    deadline: datetime | None
    summary: str | None
    description: str | None
    fallback: str
    has_event: bool
    precondition_keyword_match: bool
    ignored_events: int = 0
    event_key: str | None = None


def calendar_event_key(event: dict[str, Any]) -> str:
    """Return a stable identity for a calendar event.

    Prefer the calendar uid. A moved end time of the same event keeps this key.
    """
    uid = event.get("uid") or event.get("id")
    if uid:
        return str(uid)
    summary = event.get("summary") or event.get("title") or ""
    start = event.get("start") or ""
    if isinstance(start, dict):
        start = start.get("dateTime") or start.get("date") or ""
    # Do not include the end time: a moved window of the same event must keep
    # the same identity so ChargePlan does not start preconditioning again.
    return f"{summary}|{start}"


def parse_target_soc(*texts: str | None) -> float | None:
    """Return the first percentage in the range 1-100 from the given texts."""
    for text in texts:
        if not text:
            continue
        for match in _PERCENT_RE.finditer(text):
            value = int(match.group(1))
            if 1 <= value <= 100:
                return float(value)
    return None


def keyword_matches(keyword: str | None, summary: str | None, description: str | None) -> bool:
    """Return True when no keyword is set or the keyword appears in the event."""
    if not keyword:
        return True
    needle = keyword.casefold()
    haystacks = [summary or "", description or ""]
    return any(needle in text.casefold() for text in haystacks)


def parse_deadline_time(value: str | time | None) -> time:
    """Parse the configured all-day deadline time."""
    if isinstance(value, time):
        return value
    raw = value or DEFAULT_ALL_DAY_DEADLINE_TIME
    parsed = dt_util.parse_time(str(raw))
    return parsed or time(8, 0)


def _is_all_day(start_raw: Any, end_raw: Any) -> bool:
    """Return True when the event looks like an all-day calendar event."""
    start_text = str(start_raw or "")
    if "T" not in start_text and " " not in start_text and start_text:
        return True
    start = _parse_event_datetime(start_raw)
    end = _parse_event_datetime(end_raw)
    if start is None or end is None:
        return False
    local_start = dt_util.as_local(start)
    local_end = dt_util.as_local(end)
    duration = local_end - local_start
    return (
        local_start.hour == 0
        and local_start.minute == 0
        and local_start.second == 0
        and duration >= timedelta(hours=23)
        and duration % timedelta(days=1) < timedelta(minutes=1)
    )


def _parse_event_datetime(value: Any) -> datetime | None:
    """Parse a calendar start or end value into a timezone-aware datetime."""
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date) and not isinstance(value, datetime):
        parsed = datetime.combine(value, time.min)
    else:
        text = str(value)
        parsed = dt_util.parse_datetime(text)
        if parsed is None:
            date_value = dt_util.parse_date(text)
            if date_value is None:
                return None
            parsed = datetime.combine(date_value, time.min)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE)
    return parsed


def event_deadline(
    event: dict[str, Any],
    all_day_time: time,
) -> datetime | None:
    """Return the charging deadline: event end time, or all-day default time."""
    start_raw = event.get("start")
    end_raw = event.get("end")
    if _is_all_day(start_raw, end_raw):
        start = _parse_event_datetime(start_raw)
        if start is None:
            return None
        local_day = dt_util.as_local(start).date()
        local_deadline = datetime.combine(local_day, all_day_time)
        if local_deadline.tzinfo is None:
            local_deadline = local_deadline.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE)
        return local_deadline
    return _parse_event_datetime(end_raw)


def select_calendar_target(
    events: list[dict[str, Any]],
    *,
    now: datetime,
    keyword: str | None = None,
    all_day_time: str | time | None = None,
    fallback: str = DEFAULT_FALLBACK_BEHAVIOR,
    precondition_keyword: str | None = None,
) -> CalendarTarget:
    """Select the next matching event whose deadline is still in the future."""
    deadline_time = parse_deadline_time(all_day_time)
    ignored = 0
    candidates: list[tuple[datetime, dict[str, Any], float]] = []

    for event in events:
        summary = event.get("summary") or event.get("title")
        description = event.get("description")
        if not keyword_matches(keyword, summary, description):
            continue
        target_soc = parse_target_soc(summary, description)
        if target_soc is None:
            ignored += 1
            warning_key = str(summary)
            if warning_key not in _WARNED_IGNORED_EVENTS:
                _LOGGER.warning(
                    "Ignoring calendar event %r because it has no valid target SoC percentage",
                    summary,
                )
                _WARNED_IGNORED_EVENTS.add(warning_key)
            continue
        deadline = event_deadline(event, deadline_time)
        if deadline is None or deadline <= now:
            continue
        candidates.append((deadline, event, target_soc))

    if not candidates:
        return CalendarTarget(
            target_soc=None,
            deadline=None,
            summary=None,
            description=None,
            fallback=fallback or FALLBACK_IDLE,
            has_event=False,
            precondition_keyword_match=False,
            ignored_events=ignored,
            event_key=None,
        )

    candidates.sort(key=lambda item: item[0])
    deadline, event, target_soc = candidates[0]
    summary = event.get("summary") or event.get("title")
    description = event.get("description")
    return CalendarTarget(
        target_soc=target_soc,
        deadline=deadline,
        summary=summary,
        description=description,
        fallback=fallback or FALLBACK_IDLE,
        has_event=True,
        precondition_keyword_match=keyword_matches(
            precondition_keyword, summary, description
        )
        if precondition_keyword
        else True,
        ignored_events=ignored,
        event_key=calendar_event_key(event),
    )


async def async_fetch_calendar_events(
    hass: HomeAssistant,
    calendar_entity: str,
    lookahead_days: int,
    now: datetime | None = None,
) -> list[dict[str, Any]] | None:
    """Read events from a Home Assistant calendar entity.

    Returns None when the calendar service call fails.
    """
    now = now or dt_util.now()
    start = now - timedelta(hours=1)
    end = now + timedelta(days=lookahead_days)
    try:
        response = await hass.services.async_call(
            "calendar",
            "get_events",
            {
                "entity_id": calendar_entity,
                "start_date_time": start.isoformat(),
                "end_date_time": end.isoformat(),
            },
            blocking=True,
            return_response=True,
        )
    except HomeAssistantError:
        if calendar_entity not in _WARNED_CALENDAR_FETCH:
            _LOGGER.warning(
                "Failed to read calendar events from %s", calendar_entity, exc_info=True
            )
            _WARNED_CALENDAR_FETCH.add(calendar_entity)
        return None

    _WARNED_CALENDAR_FETCH.discard(calendar_entity)

    if not isinstance(response, dict):
        return []
    payload = response.get(calendar_entity, response)
    if isinstance(payload, dict):
        events = payload.get("events", [])
    else:
        events = payload
    return events if isinstance(events, list) else []


async def async_get_calendar_target(
    hass: HomeAssistant,
    config: dict[str, Any],
    now: datetime | None = None,
) -> CalendarTarget | None:
    """Fetch calendar events and return the next charging target.

    Returns None when the calendar could not be read, so callers can keep the last target.
    """
    now = now or dt_util.now()
    calendar_entity = config.get(CONF_CALENDAR_ENTITY)
    fallback = config.get(CONF_FALLBACK_BEHAVIOR, DEFAULT_FALLBACK_BEHAVIOR)
    if not calendar_entity:
        return CalendarTarget(
            target_soc=None,
            deadline=None,
            summary=None,
            description=None,
            fallback=fallback,
            has_event=False,
            precondition_keyword_match=False,
            event_key=None,
        )
    events = await async_fetch_calendar_events(
        hass,
        calendar_entity,
        int(config.get(CONF_LOOKAHEAD_DAYS, DEFAULT_LOOKAHEAD_DAYS)),
        now,
    )
    if events is None:
        return None
    return select_calendar_target(
        events,
        now=now,
        keyword=config.get(CONF_CALENDAR_KEYWORD) or None,
        all_day_time=config.get(CONF_ALL_DAY_DEADLINE_TIME, DEFAULT_ALL_DAY_DEADLINE_TIME),
        fallback=fallback,
        precondition_keyword=config.get(CONF_PRECONDITION_KEYWORD) or None,
    )
