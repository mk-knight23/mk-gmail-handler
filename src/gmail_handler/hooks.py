"""Reply hooks and calls-to-action.

Grounded in what actually works when replying to recruiters:

  * one specific, researched line about *their* company or the role
    (a generic "I came across your posting" gets ignored);
  * a short body — five to ten lines, no wall of text;
  * a single, concrete ask (a call, a slot, a resume) rather than "let me know";
  * explicit availability and timezone, so the recruiter can book immediately;
  * links for proof (portfolio, GitHub, LinkedIn).

Hooks never invent company facts.  If we have a verified note we use it;
otherwise the hook talks about the role, which the application ledger supports.
"""

from __future__ import annotations

import re

DEFAULT_TZ = "IST (UTC+5:30)"

# category -> call to action.  Keep each to one or two sentences.
_CTA: dict[str, str] = {
    "interview_invitation": (
        "Happy to jump on a call — I'm on {tz} and can flex to your working hours. "
        "Send the slot that suits you and I'll confirm straight away."
    ),
    "interview_scheduling": (
        "I'm on {tz}. Send two or three windows that work on your side and I'll "
        "confirm the one that fits best."
    ),
    "availability_inquiry": (
        "I'm on {tz} and can flex to your working hours — happy to do mornings or "
        "evenings your time. Tell me what suits and I'll lock it in."
    ),
    "interview_confirmation": (
        "Confirmed — I'll be there. If a calendar invite is coming separately, "
        "please send it to {email}."
    ),
    "request_resume": (
        "I've attached my resume for this role. If a different variant is more "
        "useful (AI engineering, client/consulting or support), say the word and "
        "I'll send that one instead."
    ),
    "recruiter_interest": (
        "I'd welcome a short intro call this week — I'm on {tz} and can work around "
        "your schedule. If it's easier, tell me the role and I'll confirm fit in writing first."
    ),
    "positive_response": (
        "I'm interested — happy to take the next step. Send a couple of times that "
        "work on your side and I'll confirm."
    ),
    "technical_screening": (
        "Happy to answer these in writing or on a call — whichever is faster for "
        "you. I'm on {tz}."
    ),
    "assessment_invitation": (
        "Thanks for sending this through — I'll complete the assessment and come "
        "back to you. If there's a deadline, let me know and I'll work to it."
    ),
    "job_description": (
        "This looks well aligned with what I do. Happy to talk through the fit on a "
        "short call — I'm on {tz}."
    ),
    "outreach": (
        "Happy to send a role-specific resume or jump on a call — whichever is "
        "more useful on your side."
    ),
    "thank_you": (
        "If something opens on your team where applied AI or production engineering "
        "is the focus, I'd be glad to be considered again."
    ),
}

# fall-back when the category is unknown
_DEFAULT_CTA = _CTA["outreach"]

# One-line hooks used when we have no verified company note.
_ROLE_HOOK = (
    "The {role} role lines up closely with the work I do every day — agentic "
    "systems, retrieval and production engineering."
)
_GENERIC_HOOK = (
    "The role looks like a strong fit for the work I do — agentic systems, "
    "retrieval and production engineering."
)


def cta_for(
    category: str | None,
    kind: str = "outreach",
    *,
    tz: str = DEFAULT_TZ,
    email: str = "",
) -> str:
    """Pick the call-to-action that moves the conversation to the next step."""
    if kind == "thank_you":
        return _CTA["thank_you"]
    key = (category or "").strip().lower()
    tpl = _CTA.get(key, _DEFAULT_CTA)
    return tpl.format(tz=tz, email=email or "this address")


def hook_line(
    company: str | None,
    role: str | None,
    *,
    verified_note: str | None = None,
    category: str | None = None,
) -> str:
    """One personalised line. Never invents facts about the company."""
    if verified_note:
        return verified_note
    if role and company:
        return (f"The {role} role at {company} sits right where my work already "
                f"lives — agentic systems, retrieval and production engineering.")
    if role:
        return _ROLE_HOOK.format(role=role)
    return _GENERIC_HOOK


def subject_for(subject_in: str, max_len: int = 60) -> str:
    """Keep the reply subject short and thread-correct."""
    s = (subject_in or "").strip()
    if not s:
        return "Re: your message"
    if not s.lower().startswith("re:"):
        s = f"Re: {s}"
    if len(s) > max_len:
        s = s[: max_len - 1].rstrip() + "…"
    return s


def is_interview_related(category: str | None) -> bool:
    c = (category or "").lower()
    return c.startswith("interview") or c in {"availability_inquiry"}
