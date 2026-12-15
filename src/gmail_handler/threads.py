"""Thread-level triage.

Gmail threads, not individual messages, are the unit of work: a recruiter
thread ends when someone replies, and a thread that has gone quiet is
"follow-up debt".  This module turns a flat list of inbox rows into thread
state so the agent can answer two questions per conversation:

    * is a reply owed?   (last message is inbound, from a human, on a category
                          that expects an answer, and we have not replied)
    * has it gone quiet? (awaiting reply for more than N days)

It is deliberately pure: no IO, no Gmail calls, no clock surprises.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from .classify import classify
from .reply_targeting import is_robot

# category -> Recruit/* label (kept in sync with the Gmail filters)
CATEGORY_LABEL = {
    "interview_invitation": "Recruit/Interview",
    "interview_scheduling": "Recruit/Interview",
    "interview_rescheduling": "Recruit/Interview",
    "interview_confirmation": "Recruit/Interview",
    "availability_inquiry": "Recruit/Interview",
    "assessment_invitation": "Recruit/Interview",
    "rejection": "Recruit/Rejection",
    "application_acknowledgement": "Recruit/Acknowledged",
    "application_status_update": "Recruit/Acknowledged",
    "follow_up": "Recruit/ActionNeeded",
    "request_resume": "Recruit/ActionNeeded",
    "request_additional_info": "Recruit/ActionNeeded",
    "technical_screening": "Recruit/ActionNeeded",
    "salary_expectation": "Recruit/ActionNeeded",
    "offer": "Recruit/ActionNeeded",
    "suspicious": "Recruit/Alerts",
    "spam": "Recruit/Alerts",
    "unrelated": "Recruit/Alerts",
    "other": "Recruit/Other",
}

# categories where a human reply is expected from us
NEEDS_REPLY = {
    "interview_invitation", "interview_scheduling", "interview_rescheduling",
    "available_inquiry", "availability_inquiry", "assessment_invitation",
    "request_resume", "request_additional_info", "technical_screening",
    "recruiter_interest", "positive_response", "job_description",
    "salary_expectation", "job_offer", "offer", "follow_up",
}

_PREFIX = re.compile(r"^\s*(?:(?:re|fwd|fw|aw|sv)\s*:\s*)+", re.I)
_DATE_FMT = "%a, %d %b %Y, %H:%M"


@dataclass
class ThreadState:
    key: str
    counterpart: str
    subject: str
    last_at: datetime | None
    unread: bool
    is_human: bool
    category: str
    label: str
    awaiting_reply: bool
    stalled_days: float

    @property
    def stalled(self) -> bool:
        return self.awaiting_reply and self.stalled_days > 0


def normalise_subject(subject: str) -> str:
    return _PREFIX.sub("", (subject or "").strip()).strip().lower()


def thread_key(subject: str, counterpart: str) -> str:
    return f"{normalise_subject(subject)}|{(counterpart or '').lower()}"


def parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    v = value.strip()
    for fmt in (_DATE_FMT, "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(v[: len(fmt) + 4], fmt)
        except ValueError:
            continue
    return None


def label_for(category: str | None) -> str:
    return CATEGORY_LABEL.get((category or "other").lower(), "Recruit/Other")


def triage(
    rows: list[dict],
    *,
    now: datetime | None = None,
    stall_after_days: float = 4.0,
    replied: set[str] | None = None,
) -> list[ThreadState]:
    """Turn inbox rows into per-thread state, most urgent first.

    Each row needs `subject`, `email`, `date` and optionally `unread`,
    `snippet`.  `replied` is a set of lowercase addresses we have already
    answered — those threads are not awaiting a reply.
    """
    now = now or datetime.now()
    replied = {a.lower() for a in (replied or set())}

    grouped: dict[str, list[dict]] = {}
    for r in rows:
        key = thread_key(r.get("subject", ""), r.get("email", ""))
        grouped.setdefault(key, []).append(r)

    out: list[ThreadState] = []
    for key, group in grouped.items():
        latest = max(group, key=lambda r: parse_date(r.get("date")) or datetime.min)
        sender = (latest.get("email") or "").strip()
        robot = is_robot(sender)
        human = not robot[0] if isinstance(robot, tuple) else not robot
        cat = classify(
            subject=latest.get("subject", ""),
            body=latest.get("snippet", "") or "",
            from_addr=sender,
        ).category
        last_at = parse_date(latest.get("date"))
        age_days = (now - last_at).total_seconds() / 86400 if last_at else 0.0
        awaits = (
            human
            and cat in NEEDS_REPLY
            and sender.lower() not in replied
            and age_days >= 0
        )
        out.append(
            ThreadState(
                key=key,
                counterpart=sender,
                subject=normalise_subject(latest.get("subject", "")),
                last_at=last_at,
                unread=bool(latest.get("unread")),
                is_human=human,
                category=cat,
                label=label_for(cat),
                awaiting_reply=awaits,
                stalled_days=round(max(0.0, age_days - stall_after_days), 1) if awaits else 0.0,
            )
        )

    out.sort(key=lambda t: (not t.awaiting_reply, -t.stalled_days, -(t.last_at.timestamp() if t.last_at else 0)))
    return out


def follow_up_debt(states: list[ThreadState]) -> list[ThreadState]:
    """Threads where we owe a reply and have been quiet past the stall window."""
    return [s for s in states if s.stalled]
