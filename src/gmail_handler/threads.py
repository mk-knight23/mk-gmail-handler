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

# Conversation stage — where this thread sits in the hiring pipeline.
_STAGE_BY_CATEGORY = {
    "offer": "offer",
    "interview_invitation": "interview", "interview_scheduling": "interview",
    "interview_rescheduling": "interview", "interview_confirmation": "interview",
    "availability_inquiry": "interview", "assessment_invitation": "interview",
    "interview_feedback": "interview",
    "rejection": "closed",
    "recruiter_interest": "screening", "positive_response": "screening",
    "technical_screening": "screening", "request_resume": "screening",
    "request_additional_info": "screening", "salary_expectation": "screening",
    "notice_period_inquiry": "screening", "job_description": "screening",
    "hr_discussion": "screening",
}

# How much attention a thread deserves (0..1) — powers the Action-Required view.
_IMPORTANCE = {
    "offer": 1.0, "interview_invitation": 1.0, "interview_scheduling": 0.95,
    "interview_rescheduling": 0.95, "interview_confirmation": 0.9,
    "assessment_invitation": 0.9, "availability_inquiry": 0.85,
    "salary_expectation": 0.85, "request_resume": 0.8, "technical_screening": 0.75,
    "request_additional_info": 0.75, "recruiter_interest": 0.7,
    "positive_response": 0.65, "job_description": 0.6, "notice_period_inquiry": 0.6,
    "interview_feedback": 0.6, "hr_discussion": 0.6, "follow_up": 0.5,
    "rejection": 0.3, "status_update": 0.25, "application_status_update": 0.25,
    "application_acknowledgement": 0.05, "spam": 0.0, "unrelated": 0.0,
    "suspicious": 0.0, "other": 0.1,
}


def stage_for(category: str | None) -> str:
    """initial | screening | interview | offer | closed"""
    return _STAGE_BY_CATEGORY.get((category or "").lower(), "initial")


def importance_for(category: str | None, *, human: bool = True, awaiting: bool = False) -> float:
    base = _IMPORTANCE.get((category or "other").lower(), 0.1)
    score = base if human else min(base, 0.2)
    if awaiting:
        score = min(1.0, score + 0.1)
    return round(score, 2)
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
    stage: str = "initial"
    importance: float = 0.0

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
                stage=stage_for(cat),
                importance=importance_for(cat, human=human, awaiting=awaits),
            )
        )

    out.sort(key=lambda t: (not t.awaiting_reply, -t.importance, -t.stalled_days,
                            -(t.last_at.timestamp() if t.last_at else 0)))
    return out


def follow_up_debt(states: list[ThreadState]) -> list[ThreadState]:
    """Threads where we owe a reply and have been quiet past the stall window."""
    return [s for s in states if s.stalled]
