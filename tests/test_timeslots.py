"""Time parsing and free-slot tests."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from gmail_handler.timeslots import free_slots, parse_proposed_times

IST = ZoneInfo("Asia/Kolkata")


def test_parses_named_month_and_time():
    slots = parse_proposed_times("Tuesday, 16 December at 3:00 PM IST", "Asia/Kolkata")
    assert len(slots) >= 1
    assert slots[0].start.hour == 15
    assert slots[0].start.day == 16
    assert slots[0].start.month == 12


def test_date_number_is_not_read_as_hour():
    slots = parse_proposed_times("We can meet on 16 December at 3:00 PM IST", "Asia/Kolkata")
    assert slots
    # The only time should be 15:00, not 16:00 from the day number.
    assert slots[0].start.hour == 15


def test_month_first_format():
    slots = parse_proposed_times("How about March 3 at 10:30 AM IST?", "Asia/Kolkata")
    assert slots
    assert slots[0].start.hour == 10 and slots[0].start.minute == 30


def test_timezone_conversion():
    slots = parse_proposed_times("16 December at 9:00 AM PST", "Asia/Kolkata")
    assert slots
    assert slots[0].tz == "America/Los_Angeles"


def test_no_time_returns_empty():
    assert parse_proposed_times("Let me know when you're free.", "Asia/Kolkata") == []


def test_no_date_returns_empty():
    assert parse_proposed_times("Does 3pm work?", "Asia/Kolkata") == []


def test_duration_applied():
    slots = parse_proposed_times("16 December at 3:00 PM IST", "Asia/Kolkata",
                                 default_duration_min=30)
    delta = slots[0].end - slots[0].start
    assert delta.total_seconds() == 30 * 60


def test_free_slots_skips_busy_and_weekends():
    # Saturday 2026-12-12 start -> must roll to Monday.
    start = datetime(2026, 12, 12, 10, 0, tzinfo=IST)
    busy = [(datetime(2026, 12, 14, 10, 0, tzinfo=IST),
             datetime(2026, 12, 14, 11, 0, tzinfo=IST))]
    slots = free_slots(busy, "Asia/Kolkata", count=3, duration_min=45,
                       start_from=start, min_lead_hours=0)
    assert len(slots) == 3
    for s in slots:
        assert s.start.weekday() < 5
        for b_start, b_end in busy:
            assert not (s.start < b_end and s.end > b_start)


def test_free_slots_are_in_working_hours():
    start = datetime(2026, 12, 14, 6, 0, tzinfo=IST)
    slots = free_slots([], "Asia/Kolkata", count=4, work_start=10, work_end=19,
                       duration_min=60, start_from=start, min_lead_hours=0)
    for s in slots:
        assert s.start.hour >= 10
        assert s.end.hour <= 19
