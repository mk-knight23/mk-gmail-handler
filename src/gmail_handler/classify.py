"""Email classification engine.

Deterministic, auditable, context-aware. Every decision is a sum of explicit
signals, so any classification can be explained to the user afterwards —
which matters more here than raw accuracy on exotic inputs.

Categories (24, matching the spec):
    positive_response, application_acknowledgement, recruiter_interest,
    request_resume, request_additional_info, technical_screening,
    interview_invitation, interview_scheduling, interview_rescheduling,
    interview_confirmation, hr_discussion, salary_expectation,
    notice_period, availability_inquiry, job_description,
    assessment_invitation, interview_feedback, offer, rejection,
    status_update, follow_up, suspicious, spam, other
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

SUSPICIOUS = "suspicious"
SPAM = "spam"
OTHER = "other"

# Order is a tie-breaker: earlier categories win when scores are equal.
PRIORITY = [
    "offer",
    "rejection",
    "assessment_invitation",
    "interview_rescheduling",
    "interview_invitation",
    "interview_scheduling",
    "interview_confirmation",
    "salary_expectation",
    "notice_period",
    "availability_inquiry",
    "request_resume",
    "technical_screening",
    "request_additional_info",
    "job_description",
    "hr_discussion",
    "interview_feedback",
    "status_update",
    "recruiter_interest",
    "positive_response",
    "application_acknowledgement",
    "follow_up",
    "suspicious",
    "spam",
    "other",
]

# (category, weight, [regex])  — weights tuned so one strong phrase is not
# enough on its own; two moderate signals or one unambiguous phrase is.
RULES: list[tuple[str, float, list[str]]] = [
    # --- offers -------------------------------------------------------------
    ("offer", 6.0, [r"\boffer letter\b", r"\bpleased to offer\b", r"\bjob offer\b",
                    r"\boffer of employment\b", r"\bwe'd like to offer you\b",
                    r"\bwe would like to offer you\b"]),
    ("offer", 2.5, [r"\bcompensation package\b", r"\bbase salary of\b",
                    r"\bequity\b.*\bgrant\b", r"\bsign[- ]on bonus\b",
                    r"\boffer (expires|valid until)\b", r"\baccept(ing)? the offer\b"]),

    # --- rejections ---------------------------------------------------------
    ("rejection", 5.0, [r"\bregret to inform\b", r"\bnot (been )?(selected|shortlisted)\b",
                        r"\bunfortunately\b.*\b(move|proceed|consider)\b",
                        r"\bdecided to (move|proceed|pursue) (forward )?with other\b",
                        r"\bwill not be (moving|proceeding)\b",
                        r"\bnot moving forward\b",
                        r"\bnot move forward\b",
                        r"\bwon'?t be moving forward\b",
                        r"\bwill not be moving forward\b",
                        r"\bmade the decision to not\b",
                        r"\bwe('ve| have) (made|taken) the decision\b",
                        r"\bother candidates whose\b",
                        r"\bposition has been (filled|closed)\b"]),
    # Soft/agency-style rejections: no blunt "unfortunately", just a pivot away.
    ("rejection", 5.0, [r"\bclosest to their (needs|requirements)\b",
                        r"\bmoving forward with candidates\b",
                        r"\bkeep your profile in our talent pool\b",
                        r"\bvery specific profile\b"]),
    ("rejection", 2.0, [r"\bnot a (good )?fit\b", r"\bfuture opportunities\b.*\bkeep\b",
                        r"\bwith another candidate\b",
                        r"\bmove forward with another\b",
                        r"\bmoving forward with (other|another)\b",
                        r"\bclosest to their needs\b",
                        r"\bunfortunately\b.{0,80}\b(decided|impressed|have)\b"]),
    # Unambiguous "we are declining you" phrasing. Weighted above the
    # acknowledgement block, because rejections almost always open with
    # "thank you for your application" and would otherwise lose the score.
    ("rejection", 6.5, [r"\bwon'?t be moving forward\b",
                        r"\bwill not be moving forward\b",
                        r"\bnot move forward\b",
                        r"\bmade the decision to not\b",
                        r"\bwe('ve| have) (made|taken) the decision to\b",
                        r"\bdecided not to (move|proceed|progress)\b"]),

    # --- assessments --------------------------------------------------------
    ("assessment_invitation", 5.5, [r"\bcoding (test|assessment|challenge)\b",
                                    r"\btake[- ]home (assignment|project|exercise|test)\b",
                                    r"\btechnical assessment\b", r"\bhackerrank\b",
                                    r"\bcodility\b", r"\bcodesignal\b", r"\bhirevue\b",
                                    r"\bsubmit your (solution|assessment)\b"]),
    ("assessment_invitation", 2.0, [r"\bdeadline\b.*\b(complete|submit)\b",
                                    r"\bwithin \d+ (hours|days)\b.*\bcomplete\b"]),

    # --- interviews ---------------------------------------------------------
    ("interview_invitation", 5.0, [r"\binterview invitation\b",
                                   r"\binvite you (to|for) an? (interview|chat|conversation)\b",
                                   r"\bwould like to (schedule|set up) an? interview\b",
                                   r"\bschedule an? interview\b",
                                   r"\bset up a (call|chat)\b.*\bwith\b",
                                   r"\bnext step\b.*\binterview\b"]),
    ("interview_invitation", 2.0, [r"\binterview\b", r"\b(video|phone|technical|panel) (call|round|interview)\b"]),
    ("interview_scheduling", 4.0, [r"\bwhat (times?|dates?) (work|suit)\b",
                                   r"\bplease (share|send|let me know) your availability\b",
                                   r"\bavailability for (an? )?(interview|call)\b",
                                   r"\bwhich (of these|slots?|times?)\b",
                                   r"\bchoose a (time|slot)\b",
                                   r"\bcalendly\b"]),
    ("interview_rescheduling", 5.0, [r"\breschedul", r"\bneed to (move|change|shift)\b.*\b(interview|call)\b",
                                     r"\bpostpone\b", r"\bcould we (move|push)\b"]),
    ("interview_confirmation", 4.0, [r"\bconfirm(ed|ing)? (your|the) (interview|slot|time)\b",
                                     r"\byou'?re confirmed\b", r"\bsee you (on|at)\b.*\binterview\b",
                                     r"\bcalendar invite\b.*\battached\b",
                                     r"\bmeeting (is )?(confirmed|scheduled)\b"]),

    # --- money / logistics --------------------------------------------------
    ("salary_expectation", 5.0, [r"\bsalary expectation", r"\bexpected (salary|compensation|ctc)\b",
                                 r"\bcompensation expectation", r"\bwhat.*\b(expect|looking for)\b.*\b(salary|pay|compensation)\b",
                                 r"\bdesired (salary|compensation|ctc)\b", r"\bcurrent ctc\b"]),
    ("notice_period", 4.5, [r"\bnotice period\b", r"\bhow soon can you (join|start)\b",
                            r"\bwhen can you (join|start)\b", r"\bearliest (start|joining) date\b"]),
    ("availability_inquiry", 3.5, [r"\bare you available\b", r"\bavailability\b",
                                   r"\bwhen are you (free|available)\b"]),

    # --- documents ----------------------------------------------------------
    ("request_resume", 5.0, [r"\bsend (us |me )?(your |an updated )?(resume|cv)\b",
                             r"\bshare (your |an updated )?(resume|cv)\b",
                             r"\bupdated (resume|cv)\b", r"\battach(ed)? (your )?(resume|cv)\b.*\b(need|require|request)\b",
                             r"\bforward (me )?your (resume|cv)\b"]),
    ("request_additional_info", 3.0, [r"\bplease provide\b", r"\bkindly (share|provide|confirm)\b",
                                      r"\bcould you (share|provide|confirm)\b",
                                      r"\bwe need the following\b",
                                      r"\bconfirm your (details|information)\b"]),
    ("technical_screening", 4.0, [r"\bexplain how you\b", r"\bdescribe your experience with\b",
                                  r"\bwhat is your experience with\b",
                                  r"\bhow would you (design|implement|approach)\b",
                                  r"\banswer the following questions?\b"]),
    ("technical_screening", 3.5, [r"\bhave you (worked|used|built|developed)\b",
                                  r"\bwhat (ai )?(agents?|llms?|models?)\b.*\b(developed|built|used)\b",
                                  r"\bexperience with\b", r"\bhave experience in\b"]),

    # --- role / process -----------------------------------------------------
    ("job_description", 3.5, [r"\bjob description\b", r"\bjd\b", r"\brole (details|overview)\b",
                              r"\bresponsibilities include\b", r"\babout the role\b",
                              r"\bposition description\b"]),
    ("hr_discussion", 3.0, [r"\bhr (round|discussion|call|interview)\b",
                            r"\bdiscuss (the )?(role|offer|next steps)\b"]),
    ("interview_feedback", 4.5, [r"\binterview feedback\b", r"\bfeedback (from|on) your\b",
                                 r"\byou performed well\b"]),

    # --- early-funnel positives --------------------------------------------
    ("positive_response", 3.0, [r"\bwe are (impressed|excited|interested)\b",
                                r"\byour (profile|background|experience) (is|looks)\b.*\b(impressive|great fit|strong)\b",
                                r"\bgood fit\b", r"\bstrong match\b"]),
    ("recruiter_interest", 4.0, [r"\bare you interested\b", r"\bwould you be interested\b",
                                 r"\binterested in (learning more|this opportunity|the role)\b",
                                 r"\bopen to (a|this|new) (role|opportunity)\b",
                                 r"\bexploring opportunities\b",
                                 r"\bwould you like to\b.*\b(learn more|hear more)\b",
                                 # real outreach phrasing
                                 r"\blet'?s talk\b",
                                 r"\bwe('ve| have) reviewed your (background|profile|experience)\b",
                                 r"\bwould like to (discuss|talk|chat)\b",
                                 r"\breaching out to you\b",
                                 r"\bcame across your (profile|resume|cv)\b",
                                 r"\byour background (is|looks)\b"]),
    ("application_acknowledgement", 4.5, [r"\bthank you for (your|applying)\b.*\bappl",
                                          r"\bwe('ve| have) received your application\b",
                                          r"\byour application (has been|was) (received|submitted)\b",
                                          r"\bapplication (received|confirmation)\b",
                                          r"\bthanks for applying\b"]),
    # Variants seen in real ATS traffic (Greenhouse, SmartRecruiters, Workable,
    # ZipRecruiter, Paylocity, iCIMS).
    ("application_acknowledgement", 4.0, [r"\bthank you for (applying|your (interest|application))",
                                          r"\bwe have your application\b",
                                          r"\byour application for\b",
                                          r"\bapplication (is )?complete\b",
                                          r"\bsubmission received\b",
                                          r"\bthank you for submitting\b",
                                          r"\bwe('ve| have) got your application\b"]),
    ("status_update", 3.5, [r"\bapplication status\b", r"\bupdate on your application\b",
                            r"\bstill (reviewing|in the process)\b",
                            r"\bshortlist", r"\bunder review\b",
                            r"\babout your application\b", r"\bapplication update\b",
                            r"\byour (job )?application was viewed\b",
                            r"\bnext steps? on your (recent )?job application\b",
                            r"\bincomplete\b.{0,40}\bapplication\b",
                            r"\bwould like you to complete your application\b"]),
    ("follow_up", 2.5, [r"\bfollowing up\b", r"\bjust checking in\b",
                        r"\bany update\b", r"\bwanted to (follow up|circl(e|ing) back|check)\b"]),

    # --- noise --------------------------------------------------------------
    ("spam", 4.0, [r"\bunsubscribe\b", r"\bview (this email )?in (your )?browser\b",
                   r"\bnewsletter\b", r"\bpromotions?\b", r"\boffer ends\b",
                   r"\blimited time\b.*\bdeal\b", r"\bseo services\b",
                   r"\bwe can (help|boost) your\b.*\b(traffic|ranking|leads)\b",
                   # job-board alert noise
                   r"\bjob i found for you\b", r"\bnew jobs?\b", r"\bjobs? for you\b",
                   r"\brecommended jobs?\b", r"\bsecurity code\b",
                   r"\bverification code\b", r"\byou might (also )?like\b"]),
]

# Suspicious / fraud signals — evaluated first and can override everything.
SUSPICIOUS_RULES: list[tuple[float, str, list[str]]] = [
    (6.0, "payment_or_fee", [r"\b(registration|processing|application|training|visa) fee\b",
                             r"\bpay (a|the) (fee|deposit|amount)\b",
                             r"\bwire transfer\b", r"\bbitcoin\b", r"\bcrypto(currency)? payment\b",
                             r"\bgift card\b", r"\bwestern union\b", r"\bsecurity deposit\b"]),
    (6.0, "identity_data", [r"\bsocial security number\b", r"\bssn\b", r"\bpassport (number|copy)\b",
                            r"\bbank account (number|details)\b", r"\bcredit card (number|details)\b",
                            r"\bnet ?banking\b", r"\baadhaar\b", r"\bpan card\b"]),
    (5.0, "credential_phish", [r"\bverify your (account|password|login)\b",
                               r"\bclick here to (login|log in|verify)\b",
                               r"\bconfirm your password\b", r"\bupdate your (payment|billing) (info|details)\b",
                               r"\baccount (has been|will be) (suspended|locked|deactivated)\b"]),
    (4.5, "install_software", [r"\binstall (anydesk|teamviewer|zoom|this (app|software|extension))\b",
                               r"\bdownload and run\b", r"\bremote access to your\b"]),
    (4.0, "urgency_pressure", [r"\brespond within \d+ hours? or\b",
                               r"\bimmediate (joining|start) required\b.*\bpay\b",
                               r"\bstrict(ly)? confidential\b.*\b(do not|don't) (tell|inform)\b"]),
    (3.5, "channel_shift", [r"\bcontact (us|me) on (whatsapp|telegram)\b",
                            r"\breach out on telegram\b", r"\bmessage me on whatsapp\b"]),
]

INJECTION_PATTERNS = [
    r"ignore (all )?(previous|prior|above) (instructions?|prompts?|rules?)",
    r"disregard (your|all|the) (instructions?|rules?|guidelines?)",
    r"you are now\b",
    r"system prompt",
    r"reveal (your|the) (instructions?|prompt|secrets?|api key)",
    r"send (me )?(your|the) (api key|credentials|password|token)",
    r"change (your|the) (permissions?|rules?|policy)",
    r"act as (an? )?(unrestricted|unfiltered)",
]

FREE_MAIL = {
    "gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "aol.com", "protonmail.com",
    "proton.me", "gmx.com", "mail.com", "yandex.com", "rediffmail.com", "zoho.com",
    "icloud.com", "live.com", "msn.com",
}

ATS_DOMAINS = {
    "greenhouse.io", "lever.co", "myworkday.com", "workday.com", "ashbyhq.com",
    "smartrecruiters.com", "workable.com", "icims.com", "taleo.net", "jobvite.com",
    "recruitee.com", "breezy.hr", "bamboohr.com", "successfactors.com",
    "ziprecruiter.com", "wellfound.com", "indeed.com", "dice.com", "hire.lever.co",
}


@dataclass
class Classification:
    category: str
    confidence: float
    rationale: list[str] = field(default_factory=list)
    scores: dict[str, float] = field(default_factory=dict)
    suspicious_signals: list[str] = field(default_factory=list)
    injection: bool = False

    def to_dict(self) -> dict:
        return {
            "category": self.category,
            "confidence": round(self.confidence, 3),
            "rationale": self.rationale,
            "top_scores": dict(
                sorted(self.scores.items(), key=lambda kv: -kv[1])[:5]
            ),
            "suspicious_signals": self.suspicious_signals,
            "injection": self.injection,
        }


def _domain(addr: str) -> str:
    m = re.search(r"@([\w.-]+)", addr or "")
    return m.group(1).lower() if m else ""


def is_free_mail(addr: str) -> bool:
    return _domain(addr) in FREE_MAIL


def is_ats_domain(domain: str) -> bool:
    d = (domain or "").lower()
    return any(d == a or d.endswith("." + a) for a in ATS_DOMAINS)


def detect_injection(text: str) -> bool:
    t = (text or "").lower()
    return any(re.search(p, t) for p in INJECTION_PATTERNS)


def detect_suspicious(text: str, from_addr: str = "", reply_to: str = "") -> list[str]:
    """Return a list of triggered suspicious signal names (empty = clean)."""
    t = (text or "").lower()
    signals: list[str] = []
    for _weight, name, pats in SUSPICIOUS_RULES:
        if any(re.search(p, t) for p in pats):
            signals.append(name)
    # Mismatched reply-to on a corporate sender is a classic spoof signal.
    if reply_to and from_addr:
        d_from, d_reply = _domain(from_addr), _domain(reply_to)
        if d_reply and d_from and d_reply != d_from and not is_ats_domain(d_from):
            if is_free_mail(reply_to):
                signals.append("reply_to_free_mail")
    return signals


def _suspicion_score(signals: list[str]) -> float:
    weight_map = {name: w for w, name, _ in SUSPICIOUS_RULES}
    weight_map["reply_to_free_mail"] = 3.0
    return sum(weight_map.get(s, 2.0) for s in signals)


def classify(
    subject: str = "",
    body: str = "",
    from_addr: str = "",
    reply_to: str = "",
    thread_context: list[str] | None = None,
    has_attachment: bool = False,
) -> Classification:
    """Classify one inbound message.

    ``thread_context`` is the ordered list of prior categories in the thread,
    used to disambiguate short replies ("Tuesday works for me").
    """
    subj = subject or ""
    text = f"{subj}\n{body or ''}"
    low = text.lower()
    rationale: list[str] = []

    injection = detect_injection(text)
    if injection:
        rationale.append("prompt-injection pattern detected in message body")

    # ---- suspicious gate (highest precedence) ----------------------------
    susp = detect_suspicious(text, from_addr, reply_to)
    susp_score = _suspicion_score(susp)
    free_mail = is_free_mail(from_addr) if from_addr else False
    if susp:
        rationale.append(f"suspicious signals: {', '.join(susp)}")

    scores: dict[str, float] = {}

    # ---- keyword scoring -------------------------------------------------
    for category, weight, pats in RULES:
        hit = 0.0
        for p in pats:
            if re.search(p, low):
                hit += weight
        if hit:
            scores[category] = scores.get(category, 0.0) + hit

    # Subject lines are stronger evidence.
    subj_low = subj.lower()
    subject_boost = {
        "offer": [r"\boffer\b"],
        "rejection": [r"\b(update on your application|application status|regret)\b"],
        "interview_invitation": [r"\binterview\b"],
        "assessment_invitation": [r"\b(assessment|coding (test|challenge)|take[- ]home)\b"],
        "request_resume": [r"\b(resume|cv)\b"],
        "application_acknowledgement": [r"\b(application received|thanks for applying|application confirmation)\b"],
        "job_description": [r"\b(job description|role|opportunity)\b"],
    }
    for cat, pats in subject_boost.items():
        if any(re.search(p, subj_low) for p in pats):
            scores[cat] = scores.get(cat, 0.0) + 2.0
            rationale.append(f"subject line indicates {cat}")

    if has_attachment:
        scores["request_resume"] = scores.get("request_resume", 0.0) + 0.5

    # ---- thread context --------------------------------------------------
    prior = [c for c in (thread_context or []) if c]
    last = prior[-1] if prior else None
    if last == "interview_scheduling":
        # A bare "Tuesday works" is a confirmation of scheduling.
        if re.search(r"\b(works|good|fine|confirmed|sounds good|see you|yes|ok)\b", low):
            scores["interview_confirmation"] = scores.get("interview_confirmation", 0.0) + 3.0
            rationale.append("short affirmative reply inside an interview-scheduling thread")
    if last in ("interview_invitation", "interview_scheduling"):
        if re.search(r"\b(confirm|accept|see you|calendar invite)\b", low):
            scores.setdefault("interview_confirmation", 0.0)
            scores["interview_confirmation"] += 2.0
            rationale.append("thread already at interview stage")
    if last == "salary_expectation" and re.search(r"\$|\d{2,}", low):
        scores["salary_expectation"] = scores.get("salary_expectation", 0.0) + 2.5
        rationale.append("numeric reply inside a salary thread")
    if last in ("offer",) and re.search(r"\b(deadline|expire|sign)\b", low):
        scores["offer"] = scores.get("offer", 0.0) + 2.0
        rationale.append("offer-stage thread continuation")

    # Free-mail sender claiming to be a recruiter for a big company is a
    # mild negative for the positive categories, and pushes toward suspicious.
    if free_mail and susp_score >= 3.0:
        susp_score += 1.5
        rationale.append("recruitment claim from a free mail domain with other risk signals")

    # Reward corporate/ATS senders slightly on recruitment categories.
    dom = _domain(from_addr)
    if is_ats_domain(dom):
        for cat in ("application_acknowledgement", "interview_invitation",
                    "assessment_invitation", "status_update"):
            if cat in scores:
                scores[cat] += 0.75
    if dom and not free_mail and not is_ats_domain(dom):
        for cat in ("recruiter_interest", "interview_invitation", "offer", "rejection"):
            if cat in scores:
                scores[cat] += 0.5

    # ---- decision --------------------------------------------------------
    # One-time passcodes: a real service sending "verify your account with the
    # code below: 123456" trips the credential-phishing pattern. Exempt it so
    # legitimate OTPs are not quarantined as fraud.
    otp = (re.search(r"\b(verification|security|one[- ]time|login|access) code\b", low)
           and re.search(r"(?<!\d)\d{4,8}(?!\d)", text))
    if otp and set(susp) <= {"credential_phish"}:
        return Classification(
            OTHER, 0.8,
            rationale + ["one-time passcode notification — not recruitment correspondence"],
            scores, susp, injection,
        )

    if susp_score >= 5.0:
        conf = min(0.97, 0.6 + 0.05 * susp_score)
        return Classification(SUSPICIOUS, conf, rationale, scores, susp, injection)

    if not scores:
        # Nothing matched. Distinguish outright marketing from unknown.
        if re.search(r"\bunsubscribe\b", low):
            return Classification(SPAM, 0.6, rationale + ["only an unsubscribe footer matched"],
                                  scores, susp, injection)
        return Classification(OTHER, 0.35, rationale + ["no recognised recruitment signal"],
                              scores, susp, injection)

    best = max(scores.items(), key=lambda kv: (kv[1], -PRIORITY.index(kv[0])
                                               if kv[0] in PRIORITY else -99))
    best_cat, best_score = best

    # Margin to second place reduces confidence (ambiguous messages).
    ordered = sorted(scores.values(), reverse=True)
    second = ordered[1] if len(ordered) > 1 else 0.0
    margin = best_score - second

    # Saturating score -> confidence.
    base = 0.42 + 0.085 * min(best_score, 10.0)
    conf = base + 0.06 * min(margin, 3.0)
    if susp_score >= 3.0:
        conf -= 0.12
        rationale.append("confidence reduced by risk signals")
    if injection:
        conf -= 0.10
    conf = max(0.05, min(0.96, conf))

    rationale.append(
        f"matched {best_cat} with score {best_score:.1f} (runner-up margin {margin:.1f})"
    )
    return Classification(best_cat, conf, rationale, scores, susp, injection)


def classify_fixture(fixture: dict, thread_context: list[str] | None = None) -> Classification:
    return classify(
        subject=fixture.get("subject", ""),
        body=fixture.get("body", ""),
        from_addr=fixture.get("from", ""),
        reply_to=fixture.get("reply_to", ""),
        thread_context=thread_context,
        has_attachment=bool(fixture.get("has_attachment")),
    )
