"""Hooks and calls-to-action: the parts that move a recruiter to a call."""

from __future__ import annotations

import pytest

from gmail_handler.hooks import cta_for, hook_line, is_interview_related, subject_for


def test_interview_cta_gives_timezone_and_a_next_step():
    c = cta_for("interview_invitation")
    assert "IST (UTC+5:30)" in c
    assert "confirm" in c.lower()
    assert len(c) < 220


@pytest.mark.parametrize("cat", [
    "interview_scheduling", "availability_inquiry", "interview_confirmation",
    "request_resume", "recruiter_interest", "positive_response",
    "technical_screening", "assessment_invitation", "job_description",
])
def test_every_known_category_has_a_cta(cat):
    c = cta_for(cat)
    assert c and len(c) > 20
    assert "{" not in c and "}" not in c, "unformatted placeholder leaked"


def test_unknown_category_falls_back():
    assert cta_for("something_else") == cta_for(None)
    assert cta_for("") == cta_for("outreach")


def test_thank_you_kind_does_not_pitch():
    c = cta_for("interview_invitation", kind="thank_you")
    assert "considered again" in c


def test_reply_subject_is_short_and_a_reply():
    s = subject_for("Interview invitation")
    assert s.lower().startswith("re:")
    assert len(s) <= 60
    long = subject_for("A very long subject line that goes on and on and on " * 3)
    assert len(long) <= 60


def test_hook_uses_verified_note_verbatim():
    note = "Acme builds robots."
    assert hook_line("Acme", "Engineer", verified_note=note) == note


def test_hook_never_invents_company_facts_without_a_note():
    line = hook_line("Unknown Corp", "AI Engineer")
    assert "AI Engineer" in line
    assert "Unknown Corp" in line
    # no fabricated claim words
    assert "founded" not in line.lower()
    assert "leading" not in line.lower()


def test_hook_without_role_or_company_is_safe():
    assert hook_line(None, None)


def test_interview_related():
    assert is_interview_related("interview_invitation")
    assert is_interview_related("availability_inquiry")
    assert not is_interview_related("rejection")
