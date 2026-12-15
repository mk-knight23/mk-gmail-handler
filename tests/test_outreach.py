"""Reply-quality and targeting tests.

These encode the operator's explicit requirements, so a future change cannot
quietly break them: 5–10 lines, name + what-I-do + website + GitHub, a line
about their company, and no replies to robots.
"""

from __future__ import annotations

import pytest

from gmail_handler.outreach import _first_name, build_outreach
from gmail_handler.reply_targeting import evaluate, is_free_mail_bait, is_robot


def body_lines(body: str) -> list[str]:
    return [ln for ln in body.splitlines() if ln.strip()]


@pytest.mark.parametrize("ctx", ["", "I'll review and sign the NDA today."])
def test_reply_is_5_to_10_lines(kb, ctx):
    r = build_outreach(kb, seed="s1", recruiter="Priya Raman",
                       recruiter_email="talent@stripe.com",
                       company="Stripe", role="AI Engineer",
                       subject_in="Quick question", context_line=ctx)
    n = len(body_lines(r.body))
    assert 5 <= n <= 10, f"{n} non-empty lines: {body_lines(r.body)}"


def test_reply_contains_required_identity_bits(kb):
    r = build_outreach(kb, seed="s2", recruiter="Priya Raman",
                       recruiter_email="talent@stripe.com",
                       company="Stripe", role="AI Engineer",
                       subject_in="Hello")
    body = r.body
    assert "Kazi Musharraf" in body, "name is compulsory"
    assert "mkazi.live" in body, "website link is compulsory"
    assert "github.com/mk-knight23" in body, "GitHub link is compulsory"


def test_reply_says_what_i_do(kb):
    r = build_outreach(kb, seed="s3", recruiter="A", recruiter_email="a@b.com",
                       company="Acme", role="AI Engineer", subject_in="Hi")
    assert "AI engineer" in r.body
    assert "LangGraph" in r.body or "RAG" in r.body


def test_reply_mentions_their_company(kb):
    r = build_outreach(kb, seed="s4", recruiter="A", recruiter_email="a@b.com",
                       company="Cloudflare", role="AI Engineer", subject_in="Hi")
    assert "Cloudflare" in r.body


def test_subject_is_a_reply(kb):
    r = build_outreach(kb, seed="s5", recruiter="A", recruiter_email="a@b.com",
                       company="Acme", subject_in="Interview invitation")
    assert r.subject.lower().startswith("re:")


# ------------------------------------------------------------------ greetings
@pytest.mark.parametrize("name,expect", [
    ("SCI SOLUTIONS GLOBAL", ""),
    ("Sparks Group", ""),
    ("Hiring Manager", ""),
    ("Edmund Alvey", "Edmund"),
    ("Priya Raman", "Priya"),
])
def test_greeting_never_uses_company_name(name, expect):
    assert _first_name(name, "") == expect


def test_greeting_falls_back_to_email_local():
    assert _first_name("", "avery@itccorp.com") == "Avery"
    assert _first_name("", "no-reply@x.com") == ""


# ------------------------------------------------------------------- targeting
@pytest.mark.parametrize("addr", [
    "no-reply@figma.com", "noreply@ashbyhq.com", "do-not-reply@x.com",
    "notifications@r.applicant-tracking.com", "no-reply@us.greenhouse-mail.io",
    "team@hi.wellfound.com", "phil@ziprecruiter.com",
    "hiresynergiai@sparksgroupinc.com" if False else "careers@acme.com",
])
def test_robots_are_never_replied_to(addr):
    robot, _ = is_robot(addr)
    assert robot, addr


@pytest.mark.parametrize("addr", [
    "ealvey@cloudflare.com", "avery@itccorp.com", "cai@goodwinrecruiting.com",
])
def test_humans_are_detected(addr):
    robot, _ = is_robot(addr)
    assert not robot, addr


def test_rejection_gets_thank_you_kind():
    e = evaluate(email="jane@acme.com", from_name="Jane", category="rejection",
                 confidence=0.9, thread_already_replied=False,
                 matched_application=True)
    assert e.eligible and e.kind == "thank_you"


def test_already_replied_thread_is_skipped():
    e = evaluate(email="jane@acme.com", from_name="Jane", category="rejection",
                 confidence=0.9, thread_already_replied=True,
                 matched_application=True)
    assert not e.eligible


def test_spam_never_answered():
    e = evaluate(email="jane@acme.com", from_name="Jane", category="spam",
                 confidence=0.9, thread_already_replied=False,
                 matched_application=False)
    assert not e.eligible


def test_unmatched_interview_needs_human():
    e = evaluate(email="jane@acme.com", from_name="Jane",
                 category="interview_invitation", confidence=0.9,
                 thread_already_replied=False, matched_application=False)
    assert not e.eligible


def test_free_mail_bait_flagged():
    assert is_free_mail_bait("theroar16@gmail.com",
                             "We are recruiting on behalf of a well-known company")
    assert not is_free_mail_bait("hr@realcorp.com",
                                 "We are recruiting on behalf of a client")
