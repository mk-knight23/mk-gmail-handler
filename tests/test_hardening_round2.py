"""Second hardening round: ingest contacts, durable intent, browser guards."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def _load_hourly():
    spec = importlib.util.spec_from_file_location(
        "hourly_scan_r2", ROOT / "scripts" / "ops" / "hourly_scan.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_browser_inbox():
    spec = importlib.util.spec_from_file_location(
        "browser_inbox_r2", ROOT / "scripts" / "ops" / "browser_inbox.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_record_sweep_populates_companies_and_recruiters(tmp_path):
    from gmail_handler.db import init_db
    from gmail_handler.ingest import link_threads, record_sweep
    from gmail_handler.matching import norm_company

    db = tmp_path / "fresh.db"
    c = init_db(db)
    try:
        c.execute(
            "INSERT INTO applications (row_hash, company, company_norm, title, status, "
            "applied_at, imported_at) VALUES ('h1', ?, ?, 'AI Engineer', 'submitted', 0, 0)",
            ("Scaled Cognition", norm_company("Scaled Cognition")))
        c.commit()
        rows = [{
            "email": "talent@scaledcognition.com",
            "name": "Scaled Cognition Talent",
            "subject": "Update on your application to Scaled Cognition",
            "snippet": "Thank you for applying for the AI Engineer role at Scaled Cognition",
            "date": "Mon, 15 Dec 2026, 10:00",
            "unread": True,
        }]
        record_sweep(c, rows)
        link_threads(c)

        assert c.execute("SELECT COUNT(*) FROM companies").fetchone()[0] >= 1
        comp = c.execute(
            "SELECT id, name, domain FROM companies WHERE name_norm=?",
            (norm_company("Scaled Cognition"),)).fetchone()
        assert comp is not None
        assert comp["domain"] == "scaledcognition.com"
        rec = c.execute(
            "SELECT email, company_id FROM recruiters WHERE email=?",
            ("talent@scaledcognition.com",)).fetchone()
        assert rec is not None
        assert rec["company_id"] == comp["id"]
        t = c.execute("SELECT company_id, application_id FROM threads").fetchone()
        assert t["company_id"] == comp["id"]
        assert t["application_id"] is not None
    finally:
        c.close()


def test_begin_send_attempt_marks_decision_sending_before_send(tmp_path):
    from gmail_handler.db import init_db

    hourly = _load_hourly()
    c = init_db(tmp_path / "h.db")
    try:
        item = {
            "idem": "hourly:v1:test1", "key": "k1", "category": "interview_invitation",
            "confidence": 0.9, "reason": "eligible", "email": "recruiter@acme.com",
            "reply_subject": "Re: Interview", "body": "Hello " * 20,
        }
        decision_id = hourly.begin_send_attempt(c, item, "send", "me@example.com")
        assert decision_id is not None

        row = c.execute(
            "SELECT status FROM decisions WHERE idempotency_key=?",
            (item["idem"],)).fetchone()
        assert row["status"] == "sending"

        intent = c.execute(
            "SELECT state, to_addr FROM send_intents WHERE decision_id=?",
            (decision_id,)).fetchone()
        assert intent is not None
        assert intent["state"] == "SEND_STARTED"
        assert intent["to_addr"] == "recruiter@acme.com"

        # Simulate a crash: the row must remain 'sending' (never 'sent'), and
        # the planning guard skips anything whose status isn't 'failed'.
        assert row["status"] != "sent"
        existing = c.execute(
            "SELECT status FROM decisions WHERE idempotency_key=?",
            (item["idem"],)).fetchone()
        assert existing["status"] != "failed"
    finally:
        c.close()


def test_finish_send_attempt_settles_intent(tmp_path):
    from gmail_handler.db import init_db

    hourly = _load_hourly()
    c = init_db(tmp_path / "h2.db")
    try:
        item = {
            "idem": "hourly:v1:test2", "key": "k2", "category": "interview_invitation",
            "confidence": 0.9, "reason": "eligible", "email": "r@acme.com",
            "reply_subject": "Re: Hi", "body": "Body text " * 10,
        }
        did = hourly.begin_send_attempt(c, item, "send", "me@example.com")
        hourly.finish_send_attempt(c, item, "sent", "", "me@example.com", did)
        state = c.execute(
            "SELECT state FROM send_intents WHERE decision_id=?", (did,)).fetchone()["state"]
        assert state == "SENT_CONFIRMED"

        item2 = dict(item, idem="hourly:v1:test3", key="k3")
        did2 = hourly.begin_send_attempt(c, item2, "send", "me@example.com")
        hourly.finish_send_attempt(c, item2, "failed", "boom", "me@example.com", did2)
        state2 = c.execute(
            "SELECT state FROM send_intents WHERE decision_id=?", (did2,)).fetchone()["state"]
        assert state2 == "FAILED"
    finally:
        c.close()


def test_browser_mail_rejects_unknown_mode():
    from gmail_handler.google.browser_mail import BrowserMailer, SendResult

    mailer = BrowserMailer()  # no __enter__: no browser needed
    res = mailer.reply(from_email="a@b.com", subject_hint="Hi", body="hello",
                       mode="bogus")
    assert isinstance(res, SendResult)
    assert res.ok is False
    assert res.mode == "bogus"


def test_browser_inbox_detects_interstitial_text():
    mod = _load_browser_inbox()
    assert mod.detect_interstitial(
        "Our systems have detected unusual traffic from your computer network.")
    assert mod.detect_interstitial("429 Too Many Requests")
    assert mod.detect_interstitial("rate limit exceeded")
    assert mod.detect_interstitial("Welcome to your Gmail inbox") == ""

    blocked = mod._blocked_result(object(), "Too many requests, slow down")
    assert blocked["ok"] is False
    assert "too many requests" in blocked["error"].lower()
