"""Thread-level triage tests."""

from __future__ import annotations

from datetime import datetime, timedelta

from gmail_handler.threads import (
    follow_up_debt,
    label_for,
    normalise_subject,
    parse_date,
    thread_key,
    triage,
)

NOW = datetime(2026, 12, 15, 12, 0)


def _row(email, subject, snippet="", when="Mon, 15 Dec 2026, 10:00", unread=True):
    return {"email": email, "subject": subject, "snippet": snippet,
            "date": when, "unread": unread}


def test_normalise_subject_strips_reply_prefixes():
    assert normalise_subject("Re: Re: Interview invitation") == "interview invitation"
    assert normalise_subject("Fwd:  Hello") == "hello"


def test_thread_key_is_stable_and_lowercased():
    assert thread_key("Re: Interview invitation", "A@B.com") == thread_key("interview invitation", "a@b.com")


def test_parse_date_reads_gmail_display_format():
    d = parse_date("Mon, 14 Dec 2026, 23:38")
    assert d is not None and d.day == 14 and d.month == 12


def test_parse_date_returns_none_for_garbage():
    assert parse_date("not a date") is None


def test_label_for_maps_categories_to_gmail_labels():
    assert label_for("interview_invitation") == "Recruit/Interview"
    assert label_for("rejection") == "Recruit/Rejection"
    assert label_for("application_acknowledgement") == "Recruit/Acknowledged"
    assert label_for(None) == "Recruit/Other"


def test_human_interview_invite_awaits_a_reply():
    rows = [_row("priya.raman@stripe.com", "Interview invitation",
                 "We would like to schedule an interview with you")]
    states = triage(rows, now=NOW)
    assert len(states) == 1
    s = states[0]
    assert s.is_human and s.awaiting_reply
    assert s.label == "Recruit/Interview"


def test_robot_acknowledgement_does_not_await_reply():
    rows = [_row("no-reply@ashbyhq.com", "Thank you for applying to Acme",
                 "Thanks for applying")]
    s = triage(rows, now=NOW)[0]
    assert not s.is_human
    assert not s.awaiting_reply


def test_already_replied_person_is_not_awaiting():
    rows = [_row("priya.raman@stripe.com", "Interview invitation",
                 "We would like to schedule an interview")]
    s = triage(rows, now=NOW, replied={"priya.raman@stripe.com"})[0]
    assert not s.awaiting_reply


def test_old_unanswered_thread_counts_as_follow_up_debt():
    rows = [_row("recruiter@acme.com", "Interview invitation",
                 "We would like to schedule an interview",
                 when="Wed, 10 Dec 2026, 09:00")]
    states = triage(rows, now=NOW)
    assert states[0].awaiting_reply
    assert states[0].stalled_days > 0
    assert [s.key for s in follow_up_debt(states)] == [states[0].key]


def test_recent_unanswered_thread_is_not_yet_stalled():
    rows = [_row("recruiter@acme.com", "Interview invitation",
                 "We would like to schedule an interview")]
    states = triage(rows, now=NOW)
    assert states[0].awaiting_reply
    assert follow_up_debt(states) == []


def test_urgent_threads_sort_first():
    rows = [
        _row("no-reply@ashbyhq.com", "Thank you for applying to Acme", "Thanks for applying"),
        _row("recruiter@acme.com", "Interview invitation",
             "We would like to schedule an interview", when="Wed, 10 Dec 2026, 09:00"),
    ]
    states = triage(rows, now=NOW)
    assert states[0].counterpart == "recruiter@acme.com"
