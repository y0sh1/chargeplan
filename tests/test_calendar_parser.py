"""Tests for the calendar parser."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from custom_components.ev_charge_planner.calendar_parser import (
    parse_target_soc,
    select_calendar_target,
)

TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 6, 1, 10, 0, tzinfo=TZ)


def test_percentage_formats() -> None:
    assert parse_target_soc("EV 80%") == 80
    assert parse_target_soc("Polestar 90%") == 90
    assert parse_target_soc("80 %") == 80
    assert parse_target_soc("SoC 75%") == 75
    assert parse_target_soc("charge", "please 66%") == 66
    assert parse_target_soc("no percent") is None
    assert parse_target_soc("0%") is None
    assert parse_target_soc("150%") is None


def test_deadline_is_event_end_time() -> None:
    events = [
        {
            "summary": "Car A 80%",
            "start": "2026-06-01T18:00:00+01:00",
            "end": "2026-06-02T07:30:00+01:00",
        }
    ]
    target = select_calendar_target(events, now=NOW, keyword="Car A")
    assert target.has_event
    assert target.target_soc == 80
    assert target.deadline == datetime(2026, 6, 2, 7, 30, tzinfo=TZ)


def test_keyword_filter_and_invalid_percentage(caplog) -> None:
    events = [
        {
            "summary": "Car B 90%",
            "start": "2026-06-01T18:00:00+01:00",
            "end": "2026-06-02T08:00:00+01:00",
        },
        {
            "summary": "Car A trip",
            "start": "2026-06-01T18:00:00+01:00",
            "end": "2026-06-02T08:00:00+01:00",
        },
        {
            "summary": "Car A 70%",
            "start": "2026-06-01T19:00:00+01:00",
            "end": "2026-06-02T09:00:00+01:00",
        },
    ]
    target = select_calendar_target(events, now=NOW, keyword="Car A")
    assert target.target_soc == 70
    assert target.ignored_events == 1


def test_all_day_event_uses_configured_time() -> None:
    events = [
        {
            "summary": "EV 85%",
            "start": "2026-06-02",
            "end": "2026-06-03",
        }
    ]
    target = select_calendar_target(events, now=NOW, all_day_time="07:15:00")
    local = target.deadline
    assert local is not None
    assert local.hour == 7
    assert local.minute == 15
    assert local.day == 2


def test_next_future_event_and_fallback() -> None:
    events = [
        {
            "summary": "EV 60%",
            "start": "2026-05-31T18:00:00+01:00",
            "end": "2026-06-01T08:00:00+01:00",
        },
        {
            "summary": "EV 90%",
            "start": "2026-06-02T18:00:00+01:00",
            "end": "2026-06-03T08:00:00+01:00",
        },
    ]
    target = select_calendar_target(events, now=NOW)
    assert target.target_soc == 90
    empty = select_calendar_target([], now=NOW, fallback="minimum_soc")
    assert empty.has_event is False
    assert empty.fallback == "minimum_soc"


def test_precondition_keyword() -> None:
    events = [
        {
            "summary": "EV 80% precondition",
            "description": "",
            "start": "2026-06-01T18:00:00+01:00",
            "end": "2026-06-02T08:00:00+01:00",
        }
    ]
    target = select_calendar_target(
        events, now=NOW, precondition_keyword="precondition"
    )
    assert target.precondition_keyword_match is True
