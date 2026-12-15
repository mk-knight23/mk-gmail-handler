"""Response composition.

Writes as the candidate — positive, interested, professional, concise,
confident, never desperate and never templated-sounding. Variation is seeded
from the thread id so two different recruiters never receive byte-identical
text, while the same thread stays consistent.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from .knowledge import KbAnswer, KnowledgeBase


@dataclass
class Draft:
    subject: str
    body: str
    template: str
    needs_approval: bool = False
    approval_reason: str = ""
    attachments: list[str] = field(default_factory=list)


def _rng(seed: str, n: int) -> int:
    return int(hashlib.sha256(seed.encode()).hexdigest(), 16) % max(n, 1)


def _pick(options: list[str], seed: str) -> str:
    return options[_rng(seed, len(options))]


def first_name(recruiter: str, email: str = "") -> str:
    if recruiter:
        cleaned = recruiter.strip().split()[0]
        if cleaned and cleaned[0].isalpha() and cleaned.lower() not in ("no", "do", "noreply"):
            return cleaned
    if email:
        local = email.split("@")[0]
        local = local.split("+")[0]
        if local and local[0].isalpha() and not any(
            x in local.lower() for x in ("noreply", "no-reply", "donotreply", "careers", "jobs", "hr")
        ):
            return local.split(".")[0].capitalize()
    return ""


def greeting(recruiter: str, email: str = "", seed: str = "") -> str:
    name = first_name(recruiter, email)
    if name:
        return _pick([f"Hi {name},", f"Hello {name},", f"Hi {name},"], seed)
    return _pick(["Hello,", "Hi there,", "Hello,"], seed)


def signoff(kb: KnowledgeBase) -> str:
    p = kb.profile
    lines = ["Best regards,", p.get("fullName", "Kazi Musharraf")]
    title = p.get("currentTitle") or "AI Engineer"
    contact = []
    if p.get("website"):
        contact.append(p["website"])
    if p.get("linkedin"):
        contact.append(p["linkedin"])
    if p.get("phoneIndia"):
        contact.append(p["phoneIndia"])
    lines.append(title + ("  |  " + "  |  ".join(contact) if contact else ""))
    return "\n".join(lines)


def _company_phrase(company: str | None) -> str:
    return f" at {company}" if company else ""


def _role_phrase(role: str | None) -> str:
    return f" for the {role} role" if role else ""


def _about_role(role: str | None) -> str:
    return f" about the {role} role" if role else " about the opportunity"


# ---------------------------------------------------------------- per-category
def build(
    category: str,
    *,
    kb: KnowledgeBase,
    seed: str,
    recruiter: str = "",
    recruiter_email: str = "",
    company: str | None = None,
    role: str | None = None,
    subject_in: str = "",
    slots: list[str] | None = None,
    kb_answer: KbAnswer | None = None,
    extra: dict | None = None,
) -> Draft:
    """Compose a reply for a classification category."""
    extra = extra or {}
    g = greeting(recruiter, recruiter_email, seed)
    so = signoff(kb)
    cp = _company_phrase(company)
    rp = _role_phrase(role)
    subj = f"Re: {subject_in}" if subject_in and not subject_in.lower().startswith("re:") else subject_in

    def d(body: str, template: str, **kw) -> Draft:
        return Draft(subject=subj, body=f"{body}\n\n{so}\n", template=template, **kw)

    # ---------------------------------------------------------------- interest
    if category in ("recruiter_interest", "positive_response"):
        opener = _pick([
            f"Thank you for reaching out{cp} — I really appreciate you getting in touch.",
            f"Thanks for the note, and for considering my application{rp}.",
            f"I appreciate you reaching out{cp}.",
        ], seed)
        body = (
            f"{g}\n\n"
            f"{opener}\n\n"
            f"I'm definitely interested in learning more{_about_role(role)}. My background is in "
            f"applied AI engineering — agentic workflows, RAG systems and production full-stack "
            f"delivery in Python and TypeScript — and this looks like a strong fit for where I "
            f"want to focus next.\n\n"
            f"Happy to share more detail or set up a conversation at a time that suits you. "
            f"What would be most useful to move forward?"
        )
        return d(body, "interest_confirmation")

    # ------------------------------------------------------------ availability
    if (category in ("availability_inquiry", "interview_scheduling")
            or (category == "interview_rescheduling" and slots)):
        slot_lines = "\n".join(f"  •  {s}" for s in (slots or [])) or "  •  (availability pending)"
        body = (
            f"{g}\n\n"
            f"Thanks for getting back to me{_about_role(role)}. My time zone is IST (UTC+5:30), "
            f"and here are a few windows that work well on my side:\n\n"
            f"{slot_lines}\n\n"
            f"All times above are IST — happy to convert to your working hours if that's easier, "
            f"and I can be flexible outside these slots if needed. If none of these work, send me "
            f"a couple of options and I'll make one fit.\n\n"
            f"Could you also confirm the format (video/phone) and share the meeting link when "
            f"it's set?"
        )
        return d(body, "availability_slots")

    # -------------------------------------------------------------- invitation
    if category == "interview_invitation":
        confirmed = extra.get("confirmed_slot")
        if extra.get("time_unparsed") and not confirmed:
            body = (
                f"{g}\n\n"
                f"Thank you for the invitation{rp} — I appreciate it, and I'd be glad to "
                f"interview with your team.\n\n"
                f"To make sure I lock in the right slot, could you confirm the exact date and "
                f"time along with the time zone? I'm on IST (UTC+5:30) and want to avoid any "
                f"mix-up before I commit to it.\n\n"
                f"Once confirmed I'll add it to my calendar straight away."
            )
            return d(body, "interview_confirm_time_request")
        if confirmed:
            body = (
                f"{g}\n\n"
                f"Thank you for the invitation{rp} — I'd be glad to join.\n\n"
                f"I've accepted the slot for {confirmed} and it's on my calendar. "
                f"Please send the meeting link or dial-in details when you have them, and let me "
                f"know if there's anything I should prepare or bring.\n\n"
                f"Looking forward to speaking with you."
            )
            return d(body, "interview_accept")
        body = (
            f"{g}\n\n"
            f"Thanks very much for the invitation{rp} — I appreciate it, and I'd be glad to "
            f"interview with your team.\n\n"
            f"The proposed time doesn't work cleanly on my side, but I'm keen to make this "
            f"happen. Could we look at an alternative? If you send two or three options, I'll "
            f"confirm one within the day.\n\n"
            f"For reference, I'm on IST (UTC+5:30)."
        )
        return d(body, "interview_alt_time")

    if category in ("interview_confirmation", "interview_rescheduling"):
        body = (
            f"{g}\n\n"
            f"Thanks for confirming — that works for me, and I've got it on my calendar.\n\n"
            f"Please do send the meeting link and the name of whoever I'll be speaking with so "
            f"I can prepare properly.\n\n"
            f"Looking forward to it."
        )
        return d(body, "interview_confirm")

    # -------------------------------------------------------------- documents
    if category == "request_resume":
        body = (
            f"{g}\n\n"
            f"Thanks for reaching out. I've attached my most recent resume{rp}.\n\n"
            f"Quick summary: 3 years of enterprise software engineering at Wipro (Citibank and "
            f"HSBC banking platforms), followed by applied AI work — agentic systems with "
            f"LangGraph and the OpenAI Agents SDK, RAG pipelines, and full-stack delivery in "
            f"Python/FastAPI and React/Next.js.\n\n"
            f"If a particular format or a role-specific version would help, let me know and "
            f"I'll send it over."
        )
        return d(body, "resume_send", attachments=extra.get("attachments", []))

    # -------------------------------------------------------------- questions
    if category in ("request_additional_info", "technical_screening", "notice_period"):
        a = kb_answer or KbAnswer(None, "UNKNOWN", "unresolved")
        if not a.usable:
            body = (
                f"{g}\n\n"
                f"Thanks for getting in touch{rp} — happy to help.\n\n"
                f"I want to make sure I give you accurate information rather than a quick guess, "
                f"so let me come back to you on the specific point you raised shortly.\n\n"
                f"In the meantime, please do let me know if there's anything else you need from "
                f"my side."
            )
            return d(body, "defer_unknown", needs_approval=True,
                     approval_reason=f"Unknown information requested: {a.note or 'unanswered question'}")

        body = (
            f"{g}\n\n"
            f"Thanks for asking. {a.value}\n\n"
            f"Happy to go into more detail if that would help — let me know what would be most "
            f"useful."
        )
        return d(body, "answer_from_kb")

    # ------------------------------------------------------------------ money
    if category == "salary_expectation":
        a = kb_answer or kb.fact("salary")
        if a.usable:
            body = (
                f"{g}\n\n"
                f"Thanks for raising this. My expectation is in the range of {a.value}, "
                f"depending on the scope of the role, the location and the overall package.\n\n"
                f"I'm happy to discuss the full picture — base, bonus and any equity or "
                f"relocation support — once we've confirmed we're aligned on the role itself."
            )
        else:
            body = (
                f"{g}\n\n"
                f"Thanks for raising this. I'd rather understand the role and its scope properly "
                f"before anchoring on a number, so could you share the range budgeted for the "
                f"position? That'll help us both check we're aligned early."
            )
        return d(body, "salary_response", needs_approval=True,
                 approval_reason="Compensation discussion always requires human approval")

    if category == "offer":
        body = (
            f"{g}\n\n"
            f"Thank you — I'm genuinely excited to receive this, and I appreciate the confidence "
            f"you and the team have shown.\n\n"
            f"I'd like to review the written details carefully before confirming anything, so "
            f"could you send across the formal offer documentation, including compensation "
            f"breakdown, start date, location/remote arrangement and any conditions?\n\n"
            f"I'll come back to you promptly with a considered response."
        )
        return d(body, "offer_acknowledge", needs_approval=True,
                 approval_reason="Job offer received — human approval required before any response")

    # ---------------------------------------------------------------- process
    if category == "job_description":
        body = (
            f"{g}\n\n"
            f"Thanks for sharing the details{rp} — this is very helpful.\n\n"
            f"Reading through it, the focus on applied AI and production engineering lines up "
            f"well with my recent work. Two things would help me assess it properly: the "
            f"team's current stack for this role, and whether the position is remote-first or "
            f"location-specific.\n\n"
            f"Happy to go deeper whenever it's convenient."
        )
        return d(body, "jd_acknowledge")

    if category == "assessment_invitation":
        body = (
            f"{g}\n\n"
            f"Thanks for sending this through — I've received the assessment and noted the "
            f"instructions.\n\n"
            f"Could you confirm the deadline in IST (UTC+5:30) and whether there are any "
            f"constraints on the environment or submission format I should account for?\n\n"
            f"I'll confirm once I've reviewed it properly."
        )
        return d(body, "assessment_received", needs_approval=True,
                 approval_reason="Assessment received — acknowledge only after review")

    if category == "rejection":
        body = (
            f"{g}\n\n"
            f"Thanks for letting me know, and for taking the time to review my application — "
            f"I appreciate the clarity.\n\n"
            f"If a role comes up where my background in applied AI and production engineering "
            f"fits, I'd welcome the chance to be considered.\n\n"
            f"Best of luck with the search."
        )
        return d(body, "rejection_thanks")

    if category == "application_acknowledgement":
        body = (
            f"{g}\n\n"
            f"Thanks for confirming — good to know my application{rp} is in.\n\n"
            f"I'm keen to move forward whenever your team is ready. If there's additional "
            f"information that would help the review, just let me know."
        )
        return d(body, "ack_thanks")

    if category == "interview_feedback":
        body = (
            f"{g}\n\n"
            f"Thanks for the feedback — I appreciate you taking the time to share it.\n\n"
            f"I'd welcome any specifics on where I could strengthen my approach, and I'm still "
            f"very much interested in the role if there's a next step."
        )
        return d(body, "feedback_thanks")

    if category == "follow_up":
        body = (
            f"{g}\n\n"
            f"Thanks for following up. I'm still interested{rp} and keen to keep things moving.\n\n"
            f"Where would you like to take it from here?"
        )
        return d(body, "followup_reply")

    if category == "status_update":
        body = (
            f"{g}\n\n"
            f"Thanks for the update — much appreciated.\n\n"
            f"I'm still very interested and happy to provide anything that would help the "
            f"process along."
        )
        return d(body, "status_thanks")

    if category in ("hr_discussion",):
        body = (
            f"{g}\n\n"
            f"Thanks for reaching out. I'd be glad to have that conversation.\n\n"
            f"Send me a couple of options and I'll confirm promptly — I'm on IST (UTC+5:30)."
        )
        return d(body, "hr_ack")

    # ------------------------------------------------------------- default/unknown
    body = (
        f"{g}\n\n"
        f"Thanks for your message — I appreciate you getting in touch{rp}.\n\n"
        f"I've noted the details and will come back to you shortly. If there's anything time "
        f"sensitive, let me know and I'll prioritise it."
    )
    return d(body, "defer_generic", needs_approval=True,
             approval_reason=f"No established response pattern for category '{category}'")


# ------------------------------------------------------------------- follow-up
def build_followup(
    *,
    kb: KnowledgeBase,
    seed: str,
    recruiter: str = "",
    recruiter_email: str = "",
    company: str | None = None,
    role: str | None = None,
    subject_in: str = "",
    attempt: int = 1,
) -> Draft:
    g = greeting(recruiter, recruiter_email, seed)
    so = signoff(kb)
    cp = _company_phrase(company)
    rp = _role_phrase(role)
    subj = f"Re: {subject_in}" if subject_in and not subject_in.lower().startswith("re:") else subject_in

    if attempt <= 1:
        body = (
            f"{g}\n\n"
            f"I wanted to follow up briefly on my application{rp}{cp and ' at ' + company}, in "
            f"case it's helpful to have this near the top of your inbox.\n\n"
            f"I'm still very interested and happy to provide anything that would help the "
            f"review move forward — additional detail on my background, availability for a "
            f"call, or a role-specific resume.\n\n"
            f"If the timing isn't right, no problem at all — just let me know and I'll check "
            f"back at a better moment."
        )
        return Draft(subject=subj, body=f"{body}\n\n{so}\n", template="followup_1")
    body = (
        f"{g}\n\n"
        f"Just circling back once more on this{rp}.\n\n"
        f"If there's no update yet, that's completely fine — I'll assume the process is still "
        f"ongoing and won't keep nudging. If the role has closed, I'd appreciate a quick note "
        f"so I can plan accordingly and focus my attention elsewhere.\n\n"
        f"Thanks again for your time."
    )
    return Draft(subject=subj, body=f"{body}\n\n{so}\n", template="followup_2")
