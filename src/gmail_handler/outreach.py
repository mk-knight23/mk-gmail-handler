"""Recruiter outreach replies — the short, personal, link-bearing response.

Spec (non-negotiable, defined by the operator):
  * 5–10 lines of body text
  * name + 3–4 lines on what I do
  * website + GitHub + LinkedIn links
  * one line about *their* company / the role
  * never fabricate company facts we cannot verify

Two flavours:
  OUTREACH   — for a live conversation (interest, questions, interviews)
  THANK_YOU  — short polite close for a rejection
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .knowledge import KnowledgeBase

# ---------------------------------------------------------------------------
# Reply hooks and calls-to-action (merged from hooks.py)
# ---------------------------------------------------------------------------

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
    "application_acknowledgement": (
        "Thanks for confirming my application is in — I'm very interested in the role and "
        "glad to provide anything else useful for the review."
    ),
    "status_update": (
        "Thanks for the update — I remain interested and happy to share anything that helps "
        "the review move forward."
    ),
    "other": (
        "Happy to send a role-specific resume or jump on a call — whichever is more useful "
        "on your side."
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


# Verified, public facts about companies that actually appear in this inbox.
# If a company is not here we do NOT invent anything: the line falls back to
# talking about the role itself, which is supported by the ledger record.
COMPANY_NOTES = {
    # --- verified from public company sources, used verbatim in replies -------
    "itc corp": "ITC's focus on infrastructure, telecom and unified-communications "
                "services is a natural home for the integration and automation work I do.",
    "sparks group": "Sparks Group has been placing IT and technical talent across the "
                    "DC-Maryland-Virginia market since 1970, which is exactly the kind of "
                    "partner I'd want representing me.",
    "n-ix": "N-iX's enterprise software engineering practice is the sort of environment "
            "where my agentic systems and RAG work would land well.",
    "mfinite consulting": "Mfinite's work across staff augmentation and IT solutions for "
                          "government and commercial clients lines up well with the delivery "
                          "experience I bring.",
    "goodwinrecruiting": "Goodwin's specialist, direct-hire approach across engineering and "
                         "IT is a good match for how I like to work with a recruiter.",
    "cloudflare": "Cloudflare's work on edge compute and the Workers platform is exactly "
                  "the kind of infrastructure AI tooling needs to run close to users.",
    "figma": "Figma's focus on collaborative product design maps well to the interface "
             "work I do alongside the AI layer.",
    "anthropic": "Anthropic's emphasis on reliable, well-behaved model systems is close to "
                 "how I approach agent design.",
    "stripe": "Stripe's developer-first product culture is the standard I hold my own API "
              "and integration work to.",
    "databricks": "Databricks sits at the centre of the data and model tooling I build "
                  "against day to day.",
    "vercel": "Vercel's deployment and DX focus is where most of my full-stack work already "
              "ships.",
    "scale ai": "Scale's work on evaluation and data quality is directly relevant to the "
                "RAG and agent pipelines I build.",
    "nuro": "Nuro's applied-autonomy work is a genuinely interesting use of real-world ML.",
    "zoominfo": "ZoomInfo's data platform work is a strong fit for the retrieval and "
                "entity-resolution side of my experience.",
    "coderabbit": "CodeRabbit's AI code-review focus lines up closely with the agentic "
                  "tooling I build.",
}


@dataclass
class OutreachReply:
    subject: str
    body: str
    template: str
    lines: int


def _first_name(recruiter: str, email: str) -> str:
    """A usable human first name, or ''.

    Employer display names ('SCI SOLUTIONS GLOBAL', 'Sparks Group') are not
    people — using them produces 'Hi Sparks', which reads as a bot.
    """
    ORG_WORDS = {"group", "solutions", "global", "inc", "ltd", "llc", "technologies",
                 "technology", "systems", "services", "consulting", "staffing",
                 "recruiting", "recruitment", "team", "careers", "talent", "hiring",
                 "labs", "ai", "software", "company", "corp", "limited"}
    if recruiter:
        parts = [p for p in re.split(r"[\s,]+", recruiter.strip()) if p]
        if parts:
            cand = parts[0].strip(".,")
            looks_org = (cand.lower() in ORG_WORDS
                         or cand.isupper()
                         or len(cand) < 3
                         or any(p.lower().strip(".,") in ORG_WORDS for p in parts))
            if (not looks_org and cand[0].isalpha()
                    and cand.lower() not in ("no", "do", "noreply", "notifications")):
                return cand
    if email:
        local = email.split("@")[0].split("+")[0]
        # Reject role/mailbox words wherever they appear: "hiresynergiai" and
        # "jobapplicant" are not names, and "Hi Hiresynergiai" reads as a bot.
        ORG_SUBSTRINGS = ("noreply", "no-reply", "donotreply", "notification", "notify",
                          "career", "job", "gmail_handler", "talent", "team", "hire",
                          "apply", "applicant", "info", "support", "admin", "contact",
                          "synerg", "mail", "hello", "care", "people", "staff")
        low = local.lower()
        if any(bad in low for bad in ORG_SUBSTRINGS):
            return ""
        if local and local[0].isalpha() and not any(ch.isdigit() for ch in local):
            return local.split(".")[0].capitalize()
    return ""


def _company_line(company: str | None, role: str | None) -> str:
    """One line about their company — verified note if we have one, else role-based."""
    note = COMPANY_NOTES.get(company.strip().lower()) if company else None
    return hook_line(company, role, verified_note=note)


def _links(kb: KnowledgeBase) -> str:
    p = kb.profile
    bits = []
    if p.get("website"):
        bits.append(f"Portfolio: {p['website']}")
    if p.get("github"):
        bits.append(f"GitHub: {p['github']}")
    if p.get("linkedin"):
        bits.append(f"LinkedIn: {p['linkedin']}")
    return "   ·   ".join(bits)


def _what_i_do(_kb: KnowledgeBase) -> list[str]:
    """3 lines, compact, grounded in the resume/profile."""
    return [
        "I'm an AI engineer with 3 years of enterprise software experience at Wipro "
        "(Citibank and HSBC platforms), now building AI products independently.",
        "I build agentic systems, RAG pipelines and multi-provider LLM applications with "
        "LangGraph and the OpenAI Agents SDK, and ship the stack around them in "
        "Python/FastAPI and React/Next.js.",
    ]


def build_outreach(
    kb: KnowledgeBase,
    *,
    seed: str,
    recruiter: str = "",
    recruiter_email: str = "",
    company: str | None = None,
    role: str | None = None,
    subject_in: str = "",
    kind: str = "outreach",
    category: str | None = None,
    context_line: str = "",
) -> OutreachReply:
    """5–10 line reply carrying name, what-I-do, links and a company line."""
    g = _first_name(recruiter, recruiter_email)
    hello = f"Hi {g}," if g else "Hello,"
    who = kb.profile.get("fullName", "Kazi Musharraf")
    role_phrase = f" for the {role} role" if role else ""
    at_company = f" at {company}" if company else ""
    company_line = _company_line(company, role)

    if kind == "thank_you":
        # Rejection: short, gracious, leaves the door open. Still carries links.
        body_lines = [
            hello,
            "",
            f"Thanks for getting back to me{role_phrase}{at_company} and for taking the "
            f"time to review the application.",
            "I appreciate the clarity — it's more useful than silence, and I'd rather know.",
            "",
            "I'll keep an eye out for roles that fit better. If something opens on your team "
            "where applied AI or production engineering is the focus, I'd be glad to be "
            "considered again.",
            "",
            _links(kb),
            "",
            "Thanks again,",
            f"{who} · AI Engineer",
        ]
        template = "outreach_thank_you"
    else:
        body_lines = [
            hello,
            "",
            f"Thanks for getting in touch{role_phrase}{at_company} — I appreciate you "
            f"taking the time.",
        ]
        body_lines += [""] + _what_i_do(kb) + [""]
        if company_line:
            body_lines += [company_line, ""]
        if context_line:
            body_lines += [context_line, ""]
        body_lines += [
            _links(kb),
            "",
            cta_for(category, kind, email=kb.profile.get("email", "")),
            "",
            "Best regards,",
            f"{who} · AI Engineer",
        ]
        template = "outreach_interest"

    body = "\n".join(body_lines).strip() + "\n"
    subj = subject_in if subject_in.lower().startswith("re:") else f"Re: {subject_in}"
    # Non-empty body lines, excluding blanks — the operator's "5 to 10 lines".
    n_lines = len([ln for ln in body.splitlines() if ln.strip()])
    return OutreachReply(subject=subj, body=body, template=template, lines=n_lines)


def build_intro_signature(kb: KnowledgeBase) -> str:
    """Standalone signature block, reusable elsewhere."""
    p = kb.profile
    return (f"{p.get('fullName')} · AI Engineer\n"
            f"{p.get('website','')} · {p.get('github','')}")
