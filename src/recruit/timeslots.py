"""Proposed-time parsing and calendar availability helpers.

Deliberately conservative: if a proposed time cannot be parsed with
confidence, the caller is told so and must ask the recruiter for alternatives
rather than guessing. Inventing availability is a worse failure than asking.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

WEEKDAYS = {
    "monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1,
    "wednesday": 2, "wed": 2, "thursday": 3, "thu": 3, "thur": 3, "thurs": 3,
    "friday": 4, "fri": 4, "saturday": 5, "sat": 5, "sunday": 6, "sun": 6,
}
MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9, "october": 10,
    "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}

TZ_ALIASES = {
    "ist": "Asia/Kolkata", "india": "Asia/Kolkata", "gmt+5:30": "Asia/Kolkata",
    "utc+5:30": "Asia/Kolkata",
    "est": "America/New_York", "edt": "America/New_York", "et": "America/New_York",
    "cst": "America/Chicago", "cdt": "America/Chicago", "ct": "America/Chicago",
    "mst": "America/Denver", "mdt": "America/Denver",
    "pst": "America/Los_Angeles", "pdt": "America/Los_Angeles", "pt": "America/Los_Angeles",
    "gmt": "Etc/GMT", "utc": "UTC", "bst": "Europe/London", "cet": "Europe/Paris",
    "cest": "Europe/Paris", "sgt": "Asia/Singapore", "hkt": "Asia/Hong_Kong",
    "aest": "Australia/Sydney", "gst": "Asia/Dubai", "ast": "Asia/Riyadh",
}

TIME_RE = re.compile(
    r"\b(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<ampm>a\.?m\.?|p\.?m\.?)?\b", re.I
)
DATE_NUM_RE = re.compile(
    r"\b(?P<m>\d{1,2})[/-](?P<d>\d{1,2})(?:[/-](?P<y>\d{2,4}))?\b")
DATE_MONTHNAME_RE = re.compile(
    r"\b(?P<d>\d{1,2})(?:st|nd|rd|th)?\s+(?P<mon>" + "|".join(MONTHS) + r")\b\.?(?:\s*,?\s*(?P<y>\d{4}))?",
    re.I)
DATE_MONTHFIRST_RE = re.compile(
    r"\b(?P<mon>" + "|".join(MONTHS) + r")\b\.?\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?(?:\s*,?\s*(?P<y>\d{4}))?",
    re.I)
TZ_RE = re.compile(
    r"\b(" + "|".join(TZ_ALIASES) + r")\b", re.I)


@dataclass
class ProposedSlot:
    start: datetime
    end: datetime
    raw: str
    tz: str

    def label(self) -> str:
        return self.start.strftime("%A, %d %B %Y at %I:%M %p %Z").replace(" 0", " ")


def _guess_tz(text: str, default_tz: str) -> str:
    m = TZ_RE.search(text or "")
    if m:
        return TZ_ALIASES[m.group(1).lower()]
    return default_tz


def parse_proposed_times(text: str, default_tz: str = "Asia/Kolkata",
                         now: datetime | None = None,
                         default_duration_min: int = 45) -> list[ProposedSlot]:
    """Extract proposed meeting times from free text.

    Returns [] when nothing can be parsed confidently. Callers must treat an
    empty result as "unknown" and ask for alternatives.
    """
    if not text:
        return []
    tz_name = _guess_tz(text, default_tz)
    tz = ZoneInfo(tz_name)
    now = now or datetime.now(tz)
    today = now.date()

    # Find explicit dates first.
    explicit_dates: list[date] = []
    for m in DATE_MONTHNAME_RE.finditer(text):
        try:
            y = int(m.group("y")) if m.group("y") else today.year
            explicit_dates.append(date(y, MONTHS[m.group("mon").lower()], int(m.group("d"))))
        except (ValueError, KeyError):
            pass
    for m in DATE_MONTHFIRST_RE.finditer(text):
        try:
            y = int(m.group("y")) if m.group("y") else today.year
            explicit_dates.append(date(y, MONTHS[m.group("mon").lower()], int(m.group("d"))))
        except (ValueError, KeyError):
            pass
    for m in DATE_NUM_RE.finditer(text):
        try:
            mm, dd = int(m.group("m")), int(m.group("d"))
            y = int(m.group("y")) if m.group("y") else today.year
            if y < 100:
                y += 2000
            explicit_dates.append(date(y, mm, dd))
        except ValueError:
            pass

    if not explicit_dates:
        for name, wd in WEEKDAYS.items():
            if re.search(rf"\b{name}\b", text, re.I):
                delta = (wd - today.weekday()) % 7
                if delta == 0:
                    delta = 7          # "Monday" said on a Monday means next week
                explicit_dates.append(today + timedelta(days=delta))
                break

    # Collect times of day. Blank out date expressions first so "16 December"
    # is never mistaken for a 16:00 time.
    time_text = text
    for pat in (DATE_MONTHNAME_RE, DATE_MONTHFIRST_RE, DATE_NUM_RE):
        time_text = pat.sub(" ", time_text)
    time_text = re.sub(r"\b(19|20)\d{2}\b", " ", time_text)

    times: list[time] = []
    for m in TIME_RE.finditer(time_text):
        hour = int(m.group("hour"))
        minute = int(m.group("minute") or 0)
        ampm = (m.group("ampm") or "").lower().replace(".", "")
        if ampm == "pm" and hour < 12:
            hour += 12
        if ampm == "am" and hour == 12:
            hour = 0
        if ampm == "" and hour <= 7:
            # "3" in an interview email almost certainly means 15:00.
            if hour <= 7:
                hour += 12
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            times.append(time(hour, minute))

    if not times or not explicit_dates:
        # A range like "10:00–10:45" yields two times; a lone time with no date
        # is not enough to act on, and vice versa.
        return []

    slots: list[ProposedSlot] = []
    duration = timedelta(minutes=default_duration_min)
    primary_date = explicit_dates[0]
    for t in times[:6]:
        try:
            start = datetime.combine(primary_date, t, tzinfo=tz)
        except ValueError:
            continue
        slots.append(ProposedSlot(start=start, end=start + duration,
                                  raw=text.strip()[:200], tz=tz_name))
    return slots


def free_slots(
    busy: list[tuple[datetime, datetime]],
    tz_name: str,
    count: int = 3,
    work_start: int = 10,
    work_end: int = 19,
    duration_min: int = 45,
    start_from: datetime | None = None,
    min_lead_hours: int = 24,
) -> list[ProposedSlot]:
    """Propose the next N free working-hour slots, skipping weekends."""
    tz = ZoneInfo(tz_name)
    cursor = start_from or datetime.now(tz)
    cursor = cursor + timedelta(hours=min_lead_hours)
    cursor = cursor.replace(minute=0, second=0, microsecond=0)
    if cursor.hour < work_start:
        cursor = cursor.replace(hour=work_start)
    elif cursor.hour >= work_end:
        cursor = (cursor + timedelta(days=1)).replace(hour=work_start)

    out: list[ProposedSlot] = []
    guard = 0
    while len(out) < count and guard < 400:
        guard += 1
        if cursor.weekday() >= 5:                     # skip Sat/Sun
            cursor = (cursor + timedelta(days=1)).replace(hour=work_start)
            continue
        end = cursor + timedelta(minutes=duration_min)
        if end.hour > work_end or (end.hour == work_end and end.minute > 0):
            cursor = (cursor + timedelta(days=1)).replace(hour=work_start)
            continue
        clash = any(cursor < b_end and end > b_start for b_start, b_end in busy)
        if not clash:
            out.append(ProposedSlot(start=cursor, end=end, raw="proposed", tz=tz_name))
            cursor = cursor + timedelta(hours=2)
        else:
            cursor = cursor + timedelta(minutes=30)
    return out
