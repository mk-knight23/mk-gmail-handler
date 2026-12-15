"""Google Calendar channel — availability checks and interview events."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from googleapiclient.discovery import build

TAG_PREFIX = "RECRUIT-THREAD:"


@dataclass
class CalendarEvent:
    id: str
    summary: str
    start: datetime
    end: datetime
    description: str = ""
    location: str = ""


class CalendarChannel:
    def __init__(self, credentials, calendar_id: str = "primary"):
        self.service = build("calendar", "v3", credentials=credentials,
                             cache_discovery=False)
        self.calendar_id = calendar_id

    # ------------------------------------------------------------------ read
    def list_events(self, time_min: datetime, time_max: datetime) -> list[CalendarEvent]:
        resp = self.service.events().list(
            calendarId=self.calendar_id,
            timeMin=time_min.isoformat(),
            timeMax=time_max.isoformat(),
            singleEvents=True,
            orderBy="startTime",
            maxResults=250,
        ).execute()
        out: list[CalendarEvent] = []
        for item in resp.get("items", []):
            start_raw = (item.get("start") or {}).get("dateTime") or (item.get("start") or {}).get("date")
            end_raw = (item.get("end") or {}).get("dateTime") or (item.get("end") or {}).get("date")
            if not start_raw:
                continue
            try:
                start = datetime.fromisoformat(start_raw.replace("Z", "+00:00"))
                end = datetime.fromisoformat(
                    (end_raw or start_raw).replace("Z", "+00:00")
                )
            except ValueError:
                continue
            out.append(CalendarEvent(
                id=item.get("id", ""), summary=item.get("summary", ""),
                start=start, end=end,
                description=item.get("description", "") or "",
                location=item.get("location", "") or "",
            ))
        return out

    def busy_intervals(self, time_min: datetime, time_max: datetime) -> list[tuple]:
        return [(e.start, e.end) for e in self.list_events(time_min, time_max)]

    def has_conflict(self, start: datetime, end: datetime) -> bool:
        """True if anything on the calendar overlaps [start, end)."""
        pad = timedelta(minutes=1)
        events = self.list_events(start - pad, end + pad)
        for e in events:
            if e.start < end and e.end > start:
                return True
        return False

    def find_by_tag(self, thread_id: str, window_days: int = 365) -> CalendarEvent | None:
        now = datetime.now(ZoneInfo("UTC"))
        for e in self.list_events(now - timedelta(days=window_days),
                                  now + timedelta(days=window_days)):
            if f"{TAG_PREFIX}{thread_id}" in e.description:
                return e
        return None

    # ----------------------------------------------------------------- write
    def create_interview_event(
        self,
        *,
        thread_id: str,
        summary: str,
        start: datetime,
        end: datetime,
        tz: str,
        description: str,
        recruiter_email: str = "",
        location: str = "",
        reminders: list[int] | None = None,
    ) -> dict:
        """Create an interview event, skipping creation if one exists for this thread."""
        existing = self.find_by_tag(thread_id)
        if existing:
            return {"status": "exists", "id": existing.id}

        reminders = reminders or [1440, 30]
        body = {
            "summary": summary,
            "description": f"{description}\n\n{TAG_PREFIX}{thread_id}",
            "start": {"dateTime": start.isoformat(), "timeZone": tz},
            "end": {"dateTime": end.isoformat(), "timeZone": tz},
            "reminders": {
                "useDefault": False,
                "overrides": [{"method": "popup", "minutes": m} for m in reminders],
            },
        }
        if location:
            body["location"] = location
        if recruiter_email:
            body["attendees"] = [{"email": recruiter_email}]

        created = self.service.events().insert(
            calendarId=self.calendar_id, body=body
        ).execute()
        return {"status": "created", "id": created.get("id", ""),
                "link": created.get("htmlLink", "")}

    def delete_event(self, event_id: str) -> None:
        self.service.events().delete(
            calendarId=self.calendar_id, eventId=event_id
        ).execute()


def now_utc() -> datetime:
    return datetime.now(ZoneInfo("UTC"))
