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
        hourly.finish_send_attempt(c, item, "sent", "", "me@example.com", did, gmail_id="m1")
        state = c.execute(
            "SELECT state FROM send_intents WHERE decision_id=?", (did,)).fetchone()["state"]
        assert state == "SENT_CONFIRMED"

        item2 = dict(item, idem="hourly:v1:test3", key="k3")
        did2 = hourly.begin_send_attempt(c, item2, "send", "me@example.com")
        # Pre-send refusal (nothing clicked) is a deterministic, retryable failure.
        hourly.finish_send_attempt(c, item2, "failed", "boom", "me@example.com", did2)
        state2 = c.execute(
            "SELECT state FROM send_intents WHERE decision_id=?", (did2,)).fetchone()["state"]
        assert state2 == "FAILED"

        item3 = dict(item, idem="hourly:v1:test4", key="k4")
        did3 = hourly.begin_send_attempt(c, item3, "send", "me@example.com")
        # Clicked but no provider id: ambiguous, blocked from replay.
        hourly.finish_send_attempt(c, item3, "send_unknown", "clicked", "me@example.com", did3)
        state3 = c.execute(
            "SELECT state FROM send_intents WHERE decision_id=?", (did3,)).fetchone()["state"]
        assert state3 == "SEND_UNKNOWN"
    finally:
        c.close()


def test_sending_decision_with_terminal_intent_is_reclaimable(tmp_path):
    """A crash between claim and outcome must not strand a 'sending' decision."""
    from gmail_handler.db import init_db

    hourly = _load_hourly()
    c = init_db(tmp_path / "reclaim.db")
    try:
        item = {
            "idem": "hourly:v1:reclaim", "key": "kr", "category": "interview_invitation",
            "confidence": 0.9, "reason": "eligible", "email": "r@acme.com",
            "reply_subject": "Re: Hi", "body": "Body text " * 10,
        }
        did = hourly.begin_send_attempt(c, item, "send", "me@example.com")
        assert did is not None
        # Simulate a crash: decision left 'sending', intent terminal, no ledger row.
        c.execute("UPDATE send_intents SET state='FAILED', error='crashed' WHERE decision_id=?",
                  (did,))
        again = hourly.begin_send_attempt(c, item, "send", "me@example.com")
        assert again == did

        # With a non-terminal intent the claim must still be refused.
        c.execute("UPDATE send_intents SET state='SEND_STARTED' WHERE decision_id=?", (did,))
        assert hourly.begin_send_attempt(c, item, "send", "me@example.com") is None
    finally:
        c.close()


def test_send_intent_history_is_append_only(conn):
    from gmail_handler import reconcile

    op = reconcile.begin_intent(
        conn, operation_id="op-append", decision_id=1, account="me@example.com",
        thread_id="t", to_addr="r@example.invalid", subject="hi", body_hash="h",
    )
    rows = conn.execute("SELECT COUNT(*) c FROM send_intent_history WHERE operation_id='op-append'")
    assert rows.fetchone()["c"] == 1
    import sqlite3
    import pytest

    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE send_intent_history SET state='X' WHERE operation_id='op-append'")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM send_intent_history WHERE operation_id='op-append'")
    assert op["state"] == "SEND_STARTED"


def test_guarded_send_permission_error_is_failed_not_unknown(conn, cfg):
    from unittest.mock import Mock
    from gmail_handler import reconcile
    from gmail_handler.db import kv_set

    kv_set(conn, "mode_override", "send")
    provider = Mock()
    provider.send.side_effect = PermissionError("Gmail sending disabled")
    res = reconcile.guarded_send(
        conn, provider, cfg=cfg, account=cfg.account_email, decision_id=9,
        thread_id="t9", to_addr="r@example.invalid", subject="hi", body="test")
    assert res["status"] == "no_channel" and res["state"] == "FAILED"
    state = conn.execute(
        "SELECT state FROM send_intents WHERE decision_id=9").fetchone()["state"]
    assert state == "FAILED"
    # A failed intent is retryable (not treated as a prior ambiguous attempt).
    res2 = reconcile.guarded_send(
        conn, provider, cfg=cfg, account=cfg.account_email, decision_id=9,
        thread_id="t9", to_addr="r@example.invalid", subject="hi", body="test")
    assert res2["status"] == "no_channel"


def test_resolve_send_outcome_semantics():
    from types import SimpleNamespace

    hourly = _load_hourly()
    unknown = SimpleNamespace(ok=False, mode="send_unknown", dispatched=True)
    refused = SimpleNamespace(ok=False, mode="send", dispatched=False)
    sent = SimpleNamespace(ok=True, mode="sent", gmail_message_id="m1", dispatched=True)
    draft = SimpleNamespace(ok=True, mode="draft", dispatched=False)
    no_id = SimpleNamespace(ok=True, mode="sent", gmail_message_id=None, dispatched=True)
    assert hourly.resolve_send_outcome("send", unknown) == "send_unknown"
    assert hourly.resolve_send_outcome("send", refused) == "failed"
    assert hourly.resolve_send_outcome("send", sent) == "sent"
    assert hourly.resolve_send_outcome("send", no_id) == "send_unknown"
    assert hourly.resolve_send_outcome("draft", draft) == "draft"
    assert hourly.resolve_send_outcome("draft", refused) == "failed"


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


def test_hourly_claim_is_exclusive_and_atomic(conn):
    import sqlite3
    import pytest
    hourly = _load_hourly()
    item = {"idem": "synthetic:1", "key": "key", "category": "interest",
            "email": "test@example.invalid"}
    conn.execute("""CREATE TRIGGER fail_claim BEFORE INSERT ON send_intents
                    BEGIN SELECT RAISE(ABORT,'claim failed'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        hourly.begin_send_attempt(conn, item, "send", "me@example.invalid")
    assert not conn.execute("SELECT * FROM decisions").fetchone()
    conn.execute("DROP TRIGGER fail_claim")
    assert hourly.begin_send_attempt(conn, item, "send", "me@example.invalid")
    assert hourly.begin_send_attempt(conn, item, "send", "me@example.invalid") is None
    assert hourly.apply_mode_cap("send", "dry_run") == "dry_run"


def test_browser_single_attempt_no_confirmation():
    from unittest.mock import Mock
    from gmail_handler.google.browser_mail import BrowserMailer
    browser = BrowserMailer()
    browser._page = Mock()
    target = browser._page.locator.return_value
    target.count.return_value = 1
    target.click.side_effect = TimeoutError()
    browser._click_once("r@example.invalid", "hi", lambda: False)
    target.click.assert_not_called()
    result = browser._click_once("r@example.invalid", "hi", lambda: True)
    target.click.assert_called_once()
    assert not result.ok and result.mode == "send_unknown"
    assert result.gmail_message_id is None


def test_provider_without_id_blocks_changed_decision(conn, cfg):
    from unittest.mock import Mock
    from gmail_handler import reconcile
    from gmail_handler.db import kv_set
    kv_set(conn, "mode_override", "send")
    provider = Mock()
    provider.send.return_value = {}
    args = dict(account=cfg.account_email, thread_id="t", to_addr="r@example.invalid",
                subject="hi", body="test", cfg=cfg)
    assert reconcile.guarded_send(conn, provider, decision_id=2, **args)["status"] == "send_unknown"
    assert reconcile.guarded_send(conn, provider, decision_id=3, **args)["status"] == "reconciliation_required"
    args["thread_id"] = "other"
    assert reconcile.guarded_send(conn, provider, decision_id=2, **args)["status"] == "reconciliation_required"
    provider.send.assert_called_once()
    assert [r[0] for r in conn.execute("SELECT state FROM send_intent_history ORDER BY id")] == [
        "SEND_STARTED", "SEND_UNKNOWN"]


def test_stop_disallows_resume_send_and_followup(cfg, conn, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from gmail_handler import cli, followup, reconcile
    from gmail_handler.db import kv_set, kv_get
    monkeypatch.setattr(cli, "_ctx", lambda args: (cfg, conn))
    kv_set(conn, "paused", "1")
    cfg.stop_file.touch()
    assert cli.cmd_resume(None) == 2
    assert cli.cmd_mode(SimpleNamespace(value="send")) == 2
    assert kv_get(conn, "paused") == "1"
    kv_set(conn, "mode_override", "send")
    kv_set(conn, "paused", "0")
    provider = Mock()
    assert followup.create_followup_decision(conn, cfg, None, {}, provider) is None
    outcome = reconcile.guarded_send(
        conn, provider, cfg=cfg, account=cfg.account_email, decision_id=1,
        thread_id="thread", to_addr="r@example.invalid", subject="test", body="test")
    assert outcome["status"] == "no_channel"
    provider.send.assert_not_called()


def test_simultaneous_claims_send_at_most_once(cfg, conn):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from unittest.mock import Mock
    from gmail_handler import reconcile
    from gmail_handler.db import connect, kv_set
    provider = Mock()
    provider.send.return_value = {"id": "msg"}
    kv_set(conn, "mode_override", "send")
    barrier = Barrier(2)

    def compete(_):
        db = connect(cfg.db_path)
        try:
            barrier.wait(timeout=5)
            return reconcile.guarded_send(
                db, provider, cfg=cfg, account=cfg.account_email, decision_id=1,
                thread_id="thread", to_addr="r@example.invalid", subject="s", body="b")["status"]
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(compete, range(2))) == ["reconciliation_required", "sent"]
    provider.send.assert_called_once()


def test_confirm_sent_resolves_ambiguous_intent(conn, cfg):
    """Operator-confirmed Sent evidence closes SEND_UNKNOWN and writes the ledger row."""
    from gmail_handler import reconcile

    conn.execute(
        """INSERT INTO decisions (idempotency_key, message_id, thread_id, category, action,
               confidence, reasons, subject, body, status, created_at, updated_at)
           VALUES ('k-confirm','m','t','interview_invitation','send',0.9,'[]','Sub','Body',
                   'sending',1.0,1.0)""")
    did = conn.execute("SELECT id FROM decisions WHERE idempotency_key='k-confirm'").fetchone()["id"]
    reconcile.begin_intent(conn, operation_id="op-confirm", decision_id=did,
                           account="me@example.com", thread_id="t", to_addr="r@acme.com",
                           subject="Sub", body_hash="h")
    reconcile.mark_intent_unknown(conn, "op-confirm", "clicked, no id")

    res = reconcile.confirm_sent(conn, "op-confirm", "18f3a9c2d1b4e5f6")
    assert res["ok"] and res["state"] == "SENT_CONFIRMED" and res["ledger_written"]
    assert conn.execute("SELECT state FROM send_intents WHERE operation_id='op-confirm'"
                        ).fetchone()["state"] == "SENT_CONFIRMED"
    assert conn.execute("SELECT status FROM decisions WHERE id=?", (did,)).fetchone()["status"] == "sent"
    led = conn.execute("SELECT * FROM send_ledger WHERE decision_id=?", (did,)).fetchone()
    assert led["gmail_message_id"] == "18f3a9c2d1b4e5f6" and led["to_addr"] == "r@acme.com"
    states = [r[0] for r in conn.execute(
        "SELECT state FROM send_intent_history WHERE operation_id='op-confirm' ORDER BY id")]
    assert states[0] == "SEND_STARTED" and states[-1] == "SENT_CONFIRMED"
    audit = conn.execute("SELECT action FROM audit_log WHERE target='op-confirm'").fetchone()
    assert audit["action"] == "intent_confirmed_sent"
    # already resolved -> refused; malformed id -> refused; unknown op -> refused
    assert reconcile.confirm_sent(conn, "op-confirm", "18f3a9c2d1b4e5f6")["ok"] is False
    assert reconcile.confirm_sent(conn, "op-confirm", "bad id!")["ok"] is False
    assert reconcile.confirm_sent(conn, "nope", "18f3a9c2d1b4e5f6")["ok"] is False
    # the report surfaces the history row count
    rep = reconcile.report_from_db(conn, account=cfg.account_email)
    assert rep["intent_history_rows"] >= 2


def test_confirm_sent_refuses_failed_intent(conn):
    from gmail_handler import reconcile

    reconcile.begin_intent(conn, operation_id="op-fail", decision_id=1, account="me@example.com",
                           thread_id="t", to_addr="r@acme.com", subject="s", body_hash="h")
    reconcile.mark_intent_failed(conn, "op-fail", "no channel")
    res = reconcile.confirm_sent(conn, "op-fail", "18f3a9c2d1b4e5f6")
    assert res["ok"] is False and "FAILED" in res["error"]

