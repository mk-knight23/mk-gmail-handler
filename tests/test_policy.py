"""Policy engine tests — the safety contract, tested directly."""

from __future__ import annotations

from gmail_handler import policy
from gmail_handler.policy import PolicyContext


def ctx(**kw):
    base = dict(category="recruiter_interest", confidence=0.9, mode="send", matched=True)
    base.update(kw)
    return PolicyContext(**base)


def test_stop_file_halts_everything(cfg):
    d = policy.decide(ctx(stop_file=True), cfg)
    assert d.action == policy.HOLD


def test_paused_halts_everything(cfg):
    d = policy.decide(ctx(paused=True), cfg)
    assert d.action == policy.HOLD


def test_own_message_ignored(cfg):
    assert policy.decide(ctx(is_self=True), cfg).action == policy.IGNORE


def test_suspicious_quarantined_never_sent(cfg):
    d = policy.decide(ctx(category="suspicious", suspicious_signals=["payment_or_fee"]), cfg)
    assert d.action == policy.QUARANTINE
    assert d.needs_approval


def test_salary_always_escalates_even_in_send_mode(cfg):
    d = policy.decide(ctx(category="salary_expectation"), cfg)
    assert d.action == policy.ESCALATE
    assert "Compensation" in d.approval_reason


def test_offer_always_escalates(cfg):
    d = policy.decide(ctx(category="offer"), cfg)
    assert d.action == policy.ESCALATE


def test_injection_escalates(cfg):
    d = policy.decide(ctx(injection=True), cfg)
    assert d.action == policy.ESCALATE


def test_low_confidence_drafts_never_sends(cfg):
    d = policy.decide(ctx(confidence=0.3), cfg)
    assert d.action == policy.DRAFT
    assert d.needs_approval


def test_unmatched_interview_escalates(cfg):
    d = policy.decide(ctx(category="interview_invitation", matched=False), cfg)
    assert d.action == policy.ESCALATE


def test_calendar_conflict_escalates(cfg):
    d = policy.decide(ctx(category="interview_invitation", calendar_conflict=True), cfg)
    assert d.action == policy.ESCALATE


def test_unverified_calendar_never_accepts(cfg):
    d = policy.decide(ctx(category="interview_invitation", calendar_known=False), cfg)
    assert d.action == policy.DRAFT
    assert d.needs_approval


def test_unknown_info_drafts(cfg):
    d = policy.decide(ctx(category="request_additional_info", unknown_info=True), cfg)
    assert d.action == policy.DRAFT
    assert d.needs_approval


def test_dry_run_never_sends(cfg):
    assert policy.decide(ctx(mode="dry_run"), cfg).action == policy.DRY_RUN


def test_draft_mode_never_sends(cfg):
    assert policy.decide(ctx(mode="draft"), cfg).action == policy.DRAFT


def test_send_mode_allows_allowlisted_category(cfg):
    d = policy.decide(ctx(category="request_resume", mode="send"), cfg)
    assert d.action == policy.SEND


def test_send_mode_still_blocks_non_allowlisted(cfg):
    d = policy.decide(ctx(category="hr_discussion", mode="send"), cfg)
    assert d.action == policy.DRAFT


def test_blocked_sender_ignored(cfg):
    d = policy.decide(ctx(sender_blocked=True, sender_block_reason="spam"), cfg)
    assert d.action == policy.IGNORE


def test_closed_thread_ignored(cfg):
    assert policy.decide(ctx(thread_closed=True), cfg).action == policy.IGNORE


def test_spam_ignored(cfg):
    assert policy.decide(ctx(category="spam"), cfg).action == policy.IGNORE


def test_ambiguous_match_drafts(cfg):
    d = policy.decide(ctx(match_ambiguous=True), cfg)
    assert d.action == policy.DRAFT


def test_unknown_mode_defaults_to_draft(cfg):
    assert policy.decide(ctx(mode="banana"), cfg).action == policy.DRAFT
