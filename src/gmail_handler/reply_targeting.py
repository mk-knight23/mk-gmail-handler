"""Who is allowed to receive an automated reply.

The single most important judgement in this system. Replying to an
unmonitored `no-reply@` address is at best wasted and at worst a bounce that
damages sender reputation; replying to hundreds of ATS receipts looks like
spam to everyone downstream. So: humans get replies, robots get silence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Local-parts that are never read by a person.
ROBOT_LOCALS = {
    "no-reply", "noreply", "no_reply", "donotreply", "do-not-reply", "do_not_reply",
    "notifications", "notification", "notify", "alerts", "mailer-daemon", "postmaster",
    "auto-reply", "autoreply", "bounce", "bounces", "jobs", "careers", "recruiting-noreply",
    "app", "appmail", "mail", "email", "hiring", "talent", "hr", "hello", "info",
    "support", "team", "admin", "system", "bot", "automation", "workflow",
}

# Domains that are automation infrastructure, not a person with an inbox.
ATS_DOMAINS = {
    "greenhouse-mail.io", "us.greenhouse-mail.io", "eu.greenhouse-mail.io",
    "hire.lever.co", "lever.co", "ashbyhq.com", "workablemail.com",
    "candidates.workablemail.com", "hire.workable.com", "breezy-mail.com",
    "smartrecruiters.com", "myworkdayjobs.com", "workday.com",
    "successfactors.eu", "sapsf.com", "icims.com", "jobvite.com", "recruitee.com",
    "bamboohr.com", "app.bamboohr.com", "ziprecruiter.com", "remail.wellfound.com",
    "hi.wellfound.com", "wellfound.com", "indeed.com", "glassdoor.com", "linkedin.com",
    "apploi.com", "crelate.net", "paylocity.com", "mail.paylocity.com",
    "acquiretm.com", "manatal.com", "mail.manatal.com", "fountain.com",
    "applicant-tracking.com", "r.applicant-tracking.com", "hackerrank.com",
    "workwolf.app", "ihire.com", "email.ihire.com", "hiretale", "turing.com",
    "upwork.com", "email.upwork.com", "remotejobsone.com", "greenhouse.io",
    "teamtailor-mail.com", "teamtailor.com", "pinpoint.email", "wizehiremail.com",
    "glassdoor.com", "monster.com", "ses.monster.com", "indeed.com",
    "indeedapply.com", "wellfound.com", "remail.wellfound.com",
    "jobvite", "taleo.net", "recruitee", "coinroutes-inc.breezy-mail.com",
    "bg.icims.com", "myworkday.com", "beamery.com", "eightfold.ai",
}

# Categories that justify a reply at all.
REPLYABLE = {
    "recruiter_interest", "positive_response", "request_additional_info",
    "request_resume", "technical_screening", "interview_invitation",
    "interview_scheduling", "interview_rescheduling", "interview_confirmation",
    "hr_discussion", "job_description", "salary_expectation", "offer",
    "notice_period", "availability_inquiry", "rejection", "status_update",
}

# Never reply to these regardless of sender.
NEVER = {"spam", "suspicious", "other"}


@dataclass
class ReplyEligibility:
    eligible: bool
    reason: str
    kind: str = "outreach"          # outreach | thank_you
    flags: list[str] = field(default_factory=list)


def _local(email: str) -> str:
    return (email or "").split("@")[0].lower().strip()


def _domain(email: str) -> str:
    return (email or "").split("@")[-1].lower().strip()


BOUNCE_PATTERNS = [
    r"address not found", r"delivery (status notification|has failed|incomplete)",
    r"mailbox (not found|unavailable|full)", r"\b550[- ]?5\.1\.1\b",
    r"couldn't be found or is unable to receive", r"undeliverable",
    r"recipient address rejected", r"no such user",
]


def is_bounce(subject: str, body: str) -> bool:
    """A delivery failure. Replying again would repeat the damage."""
    blob = f"{subject or ''} {body or ''}".lower()
    return any(re.search(p, blob) for p in BOUNCE_PATTERNS)


def is_robot(email: str) -> tuple[bool, str]:
    local, dom = _local(email), _domain(email)
    if not local or not dom:
        return True, "malformed address"
    for bad in ROBOT_LOCALS:
        if local == bad or local.startswith(bad + "+") or local.startswith(bad + "."):
            return True, f"automated local-part '{local}'"
    for bad in ("noreply", "no-reply", "donotreply", "do-not-reply", "notification",
                "no.reply"):
        if bad in local:
            return True, f"automated local-part '{local}'"
    if (dom in {"messages.naukri.com", "hey.simplify.jobs", "substack.com"}
            or (dom == "naukri.com" and local.endswith("="))
            or (local, dom) in {("reviews", "ambitionbox.com"), ("jushey", "tryinstahyre.com")}):
        return True, "newsletter or job-board relay"
    if dom in ATS_DOMAINS:
        return True, f"ATS/automation domain '{dom}'"
    # Subdomains too: xelix.teamtailor-mail.com, us.greenhouse-mail.io, etc.
    for bad in ATS_DOMAINS:
        if dom.endswith("." + bad):
            return True, f"ATS/automation domain '{dom}'"
    for suffix in (".breezy-mail.com", ".greenhouse-mail.io", ".workablemail.com",
                   ".remail.wellfound.com", ".applicant-tracking.com",
                   ".teamtailor-mail.com", ".pinpoint.email", ".wizehiremail.com"):
        if dom.endswith(suffix):
            return True, f"ATS/automation domain '{dom}'"
    return False, ""


def evaluate(
    *,
    email: str,
    from_name: str,
    category: str,
    confidence: float,
    thread_already_replied: bool,
    matched_application: bool,
    suspicious_signals: list[str] | None = None,
    free_mail_bait: bool = False,
    subject_hint: str = "",
    body_hint: str = "",
) -> ReplyEligibility:
    suspicious_signals = suspicious_signals or []

    if suspicious_signals:
        return ReplyEligibility(False, f"risk signals: {', '.join(suspicious_signals)}")

    if is_bounce(subject_hint, body_hint):
        return ReplyEligibility(False, "delivery failure / bounce — recipient is not valid")

    if category in NEVER:
        return ReplyEligibility(False, f"category '{category}' is not replyable")

    robot, why = is_robot(email)
    if robot:
        return ReplyEligibility(False, f"no human inbox on the other end ({why})")

    if free_mail_bait:
        return ReplyEligibility(
            False, "staffing bait from a free-mail address — do not engage")

    if thread_already_replied:
        return ReplyEligibility(False, "already replied in this thread")

    if category not in REPLYABLE:
        return ReplyEligibility(False, f"category '{category}' not in reply set")

    if confidence < 0.55:
        return ReplyEligibility(False, f"low confidence ({confidence:.2f})")

    # Rejections get a short gracious close, everything else a proper reply.
    if category == "rejection":
        return ReplyEligibility(True, "polite thank-you on rejection", kind="thank_you")

    if category in ("interview_invitation", "interview_scheduling",
                    "interview_rescheduling", "interview_confirmation",
                    "offer", "salary_expectation") and not matched_application:
        return ReplyEligibility(
            False, "interview/offer talk but no application matched — needs a human")

    return ReplyEligibility(True, "human sender, replyable category", kind="outreach")


def is_free_mail_bait(email: str, body: str, from_name: str = "") -> bool:
    """Free-mail address claiming to recruit for an unnamed company."""
    dom = _domain(email)
    if dom not in ("gmail.com", "yahoo.com", "outlook.com", "hotmail.com",
                   "protonmail.com", "rediffmail.com"):
        return False
    blob = (body or "").lower()
    return bool(re.search(r"on behalf of|our client|well[- ]known company|"
                          r"forward your resume|kindly share", blob))
