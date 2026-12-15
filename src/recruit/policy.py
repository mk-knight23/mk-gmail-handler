"""Permission policy engine.

This module is deliberately deterministic. It is the only thing that decides
whether the agent may speak to a human on the candidate's behalf, and it never
consults a language model to make that call.

Guiding rule: the default is always the least consequential action. When in
doubt -> draft. When consequential -> escalate. Never send.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Actions
SEND = "send"
DRAFT = "draft"
ESCALATE = "escalate"
IGNORE = "ignore"
QUARANTINE = "quarantine"
HOLD = "hold"
DRY_RUN = "dry_run"

# Categories where a human must approve regardless of mode or confidence.
INHERENTLY_SENSITIVE = {
    "salary_expectation": "Compensation discussion",
    "offer": "Job offer",
    "suspicious": "Suspicious communication",
    "unknown_info": "Unknown information requested",
}

# Categories that are meaningless (and risky) to answer when unmatched.
NEEDS_APPLICATION_CONTEXT = {
    "interview_invitation",
    "interview_scheduling",
    "interview_confirmation",
    "interview_rescheduling",
    "offer",
    "rejection",
    "status_update",
    "assessment_invitation",
    "interview_feedback",
}


@dataclass
class PolicyContext:
    category: str
    confidence: float
    mode: str                       # dry_run | draft | send
    paused: bool = False
    stop_file: bool = False
    matched: bool = False
    match_confidence: float = 0.0
    match_ambiguous: bool = False
    injection: bool = False
    suspicious_signals: list[str] = field(default_factory=list)
    calendar_conflict: bool = False
    calendar_known: bool = True
    unknown_info: bool = False
    sender_blocked: bool = False
    sender_block_reason: str = ""
    thread_closed: bool = False
    is_auto_reply: bool = False
    is_self: bool = False
    has_resume_attachment: bool = False


@dataclass
class PolicyDecision:
    action: str
    reasons: list[str] = field(default_factory=list)
    needs_approval: bool = False
    approval_reason: str = ""

    def to_dict(self) -> dict:
        return {
            "action": self.action,
            "reasons": self.reasons,
            "needs_approval": self.needs_approval,
            "approval_reason": self.approval_reason,
        }


def decide(ctx: PolicyContext, cfg) -> PolicyDecision:
    reasons: list[str] = []
    allow_auto = cfg.allowed_auto_categories
    always_escalate = cfg.always_escalate_categories
    min_conf = float(cfg.get("safety.min_confidence_auto", 0.72))

    def out(action: str, *, needs_approval: bool = False, approval_reason: str = "") -> PolicyDecision:
        return PolicyDecision(action, reasons, needs_approval, approval_reason)

    # ---- 0. hard stops ---------------------------------------------------
    if ctx.stop_file:
        reasons.append("STOP file present")
        return out(HOLD)
    if ctx.paused:
        reasons.append("automation paused by operator")
        return out(HOLD)
    if ctx.is_self:
        reasons.append("message originated from the agent's own account")
        return out(IGNORE)
    if ctx.thread_closed:
        reasons.append("thread is closed; no further contact")
        return out(IGNORE)

    # ---- 1. hostile / untrusted input -----------------------------------
    if ctx.suspicious_signals:
        reasons.append(f"risk signals: {', '.join(ctx.suspicious_signals)}")
        return out(QUARANTINE, needs_approval=True,
                   approval_reason="Suspicious communication quarantined for human review")

    if ctx.category == "suspicious":
        reasons.append("classified as suspicious recruitment communication")
        return out(QUARANTINE, needs_approval=True,
                   approval_reason="Suspicious communication quarantined for human review")

    if ctx.category == "spam":
        reasons.append("classified as bulk/marketing mail")
        return out(IGNORE)

    # ---- 2. blocked sender ----------------------------------------------
    if ctx.sender_blocked:
        reasons.append(f"sender excluded from automation: {ctx.sender_block_reason}")
        return out(IGNORE)

    # ---- 3. auto-generated mail (no reply loop) --------------------------
    if ctx.is_auto_reply and ctx.category in ("application_acknowledgement", "status_update"):
        reasons.append("automated/no-reply notification; logging only to avoid a mail loop")
        return out(IGNORE)

    # ---- 4. prompt injection --------------------------------------------
    if ctx.injection:
        reasons.append("prompt-injection attempt detected; message content is not trusted")
        return out(ESCALATE, needs_approval=True,
                   approval_reason="Prompt-injection attempt in inbound email")

    # ---- 5. inherently sensitive categories -----------------------------
    if ctx.category in INHERENTLY_SENSITIVE:
        reasons.append(INHERENTLY_SENSITIVE[ctx.category] + " requires human approval")
        return out(ESCALATE, needs_approval=True,
                   approval_reason=INHERENTLY_SENSITIVE[ctx.category])
    if ctx.category in always_escalate:
        reasons.append(f"category '{ctx.category}' is on the always-escalate list")
        return out(ESCALATE, needs_approval=True,
                   approval_reason=f"Category {ctx.category} requires approval")

    # ---- 6. unknown information -----------------------------------------
    if ctx.unknown_info:
        reasons.append("the requested information is not established (UNKNOWN provenance)")
        return out(DRAFT, needs_approval=True,
                   approval_reason="Reply deferred pending facts the agent cannot verify")

    # ---- 7. context requirements ----------------------------------------
    if ctx.category in NEEDS_APPLICATION_CONTEXT and not ctx.matched:
        reasons.append("no submitted application matched this conversation")
        return out(ESCALATE, needs_approval=True,
                   approval_reason="Cannot verify which application this refers to")

    if ctx.matched and ctx.match_ambiguous:
        reasons.append("ambiguous application match (several roles at the same company)")
        return out(DRAFT, needs_approval=True,
                   approval_reason="Ambiguous application match")

    # ---- 8. calendar ------------------------------------------------------
    if ctx.category in ("interview_invitation", "interview_confirmation",
                        "interview_rescheduling"):
        if ctx.calendar_conflict:
            reasons.append("proposed interview time conflicts with an existing commitment")
            return out(ESCALATE, needs_approval=True,
                       approval_reason="Interview time conflict")
        if not ctx.calendar_known:
            reasons.append("calendar availability could not be verified")
            return out(DRAFT, needs_approval=True,
                       approval_reason="Calendar unverified — refusing to accept a slot blindly")

    # ---- 9. confidence gate ---------------------------------------------
    if ctx.confidence < min_conf:
        reasons.append(
            f"classification confidence {ctx.confidence:.2f} below auto threshold {min_conf:.2f}"
        )
        return out(DRAFT, needs_approval=True, approval_reason="Low classification confidence")

    # ---- 10. mode gates ---------------------------------------------------
    if ctx.mode == "dry_run":
        reasons.append("dry-run mode: classify and record only")
        return out(DRY_RUN)

    if ctx.category not in allow_auto:
        reasons.append(f"category '{ctx.category}' is not on the auto-send allowlist")
        return out(DRAFT, needs_approval=True,
                   approval_reason=f"Category {ctx.category} not authorized for automatic sending")

    if ctx.mode == "draft":
        reasons.append("draft-only mode")
        return out(DRAFT)

    if ctx.mode == "send":
        reasons.append("all policy gates passed in send mode")
        return out(SEND)

    reasons.append(f"unrecognised mode '{ctx.mode}'; defaulting to draft")
    return out(DRAFT)


def check_calendar(category: str, has_conflict: bool, known: bool) -> tuple[bool, bool]:
    """Small helper so callers express intent rather than bool juggling."""
    return has_conflict, known
