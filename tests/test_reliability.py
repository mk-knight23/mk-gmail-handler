"""Regression tests for the reliability fixes (0.10.0)."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from gmail_handler.dashboard.app import _mask, _summary, load_or_create_token

ROOT = Path(__file__).resolve().parents[1]
HOURLY = (ROOT / "scripts" / "ops" / "hourly_scan.py").read_text(encoding="utf-8")


# ------------------------------------------------------------------ scheduler
def test_scheduler_respects_mode_precedence():
    """CLI flag > operator mode_override > config default — never a stale key."""
    assert 'kv_get(conn, "mode_override")' in HOURLY
    assert 'cfg.get("mode.default"' in HOURLY
    assert "reply_mode" in HOURLY  # legacy key is cleaned up, not honoured
    assert 'DELETE FROM kv WHERE key=\'reply_mode\'' in HOURLY


def test_draft_mode_can_never_send():
    """The old thank-you bypass that sent mail in draft mode is gone."""
    assert "thank_you_always_send" not in HOURLY
    assert 'do_send = (mode == "send") or' not in HOURLY


def test_dry_run_returns_before_any_send():
    assert 'if args.dry or mode == "dry_run":' in HOURLY


def test_scheduler_routes_through_policy_engine():
    assert "policy_decide(" in HOURLY
    assert "PolicyContext(" in HOURLY
    assert 'pcd.action' in HOURLY or 'pdec.action' in HOURLY


def test_scheduler_syncs_ledger():
    assert "import_ledger" in HOURLY


# ------------------------------------------------------------------- metrics
def _msg(conn, mid, thread_id, category, direction="in"):
    conn.execute(
        "INSERT INTO messages (id, thread_id, direction, from_addr, subject, received_at, category) "
        "VALUES (?,?,?,?,?,?,?)",
        (mid, thread_id, direction, "x@y.com", "s", 0, category))


def test_recruiter_responses_exclude_acknowledgements(conn):
    _msg(conn, "m1", "t1", "application_acknowledgement")
    _msg(conn, "m2", "t2", "application_acknowledgement")
    _msg(conn, "m3", "t3", "interview_invitation")
    conn.commit()
    s = _summary(conn)
    assert s["recruiter_responses"] == 1, "acknowledgements must not count as recruiter replies"


def test_submitted_excludes_uncertain(conn):
    conn.execute(
        "INSERT INTO applications (row_hash, company, company_norm, title, status, applied_at, imported_at) "
        "VALUES ('a','Acme','acme','Eng','submitted',0,0)")
    conn.execute(
        "INSERT INTO applications (row_hash, company, company_norm, title, status, applied_at, imported_at) "
        "VALUES ('b','Beta','beta','Eng','unknown_result_after_submit',0,0)")
    conn.commit()
    assert _summary(conn)["applications_submitted"] == 1


# ------------------------------------------------------------------ dashboard
def test_dashboard_token_is_created_private_and_stable(cfg):
    tok = load_or_create_token(cfg)
    assert len(tok) >= 24
    path = Path(cfg.db_path).parent / "dashboard.token"
    assert path.exists()
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert load_or_create_token(cfg) == tok


def test_mask_hides_local_part():
    assert _mask("priya.raman@stripe.com") == "p***@stripe.com"
    assert _mask("") == ""
