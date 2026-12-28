"""Offline tests for durable outbound intents and sent reconciliation.

Covers the historical three-versus-five discrepancy with synthetic records,
crash-after-send semantics (no automatic resend), duplicate/ambiguous/account
classification, late STOP/pause, and duplicate-approval replay.
"""

from __future__ import annotations

from conftest import FakeGmail, RecordingNotifier, make_message
from gmail_handler import reconcile
from gmail_handler.db import kv_set
from gmail_handler.pipeline import Processor

ACCOUNT = "candidate@example.invalid"


class CrashAfterSendGmail(FakeGmail):
    """Simulates a provider call that was accepted and then the process died."""

    def send(self, **kw):
        self.sent.append(kw)
        raise RuntimeError("connection reset after request accepted")


def _build(conn, cfg, kb, fixtures, names, *, mode="send", gmail_cls=FakeGmail):
    msgs = [make_message(fixtures[n]) for n in names]
    gmail = gmail_cls({m.id: m for m in msgs})
    kv_set(conn, "mode_override", mode)
    proc = Processor(conn, cfg, kb, gmail=gmail, notifier=RecordingNotifier())
    return proc, gmail, msgs


# ---------------------------------------------------------- historical shape
def test_three_local_and_five_sent_reconciles_to_three_matches_two_unexplained():
    local = [
        {"gmail_message_id": str(i), "thread_id": f"t{i}", "to_addr": "r@example.invalid"}
        for i in (1, 2, 3)
    ]
    sent = [
        {"gmail_message_id": str(i), "thread_id": f"t{i}", "to_addr": "r@example.invalid"}
        for i in (1, 2, 3, 4, 5)
    ]
    report = reconcile.reconcile(local, sent, account=ACCOUNT, now=1.0)
    counts = report["counts"]
    assert counts["matched"] == 3
    assert counts["sent_only"] == 2
    assert counts["local_only"] == 0
    assert counts["duplicate_local"] == 0
    assert counts["duplicate_sent"] == 0
    assert [r["gmail_message_id"] for r in report["sent_only"]] == ["4", "5"]
    assert "not proof" in report["note"]


def test_duplicates_on_both_sides_are_reported_not_collapsed():
    local = [
        {"gmail_message_id": "1"},
        {"gmail_message_id": "1"},
        {"gmail_message_id": "2"},
    ]
    sent = [
        {"gmail_message_id": "1"},
        {"gmail_message_id": "2"},
        {"gmail_message_id": "2"},
        {"gmail_message_id": "3"},
    ]
    report = reconcile.reconcile(local, sent, account=ACCOUNT)
    counts = report["counts"]
    assert counts["matched"] == 2
    assert counts["duplicate_local"] == 1
    assert counts["duplicate_sent"] == 1
    assert counts["sent_only"] == 1
    assert {d["gmail_message_id"] for d in report["duplicate_local"]} == {"1"}
    assert {d["gmail_message_id"] for d in report["duplicate_sent"]} == {"2"}


def test_missing_stable_id_is_ambiguous_and_never_subject_matched():
    local = [
        {"gmail_message_id": "", "subject": "Re: AI Engineer",
         "thread_id": "t1", "to_addr": "recruiter@acme.example"},
    ]
    sent = [
        {"gmail_message_id": "abc123", "subject": "Re: AI Engineer",
         "thread_id": "t1", "to_addr": "recruiter@acme.example"},
    ]
    report = reconcile.reconcile(local, sent, account=ACCOUNT)
    counts = report["counts"]
    assert counts["matched"] == 0
    assert counts["ambiguous_local"] == 1
    assert counts["sent_only"] == 1
    assert counts["local_only"] == 0


def test_account_mismatch_is_separated_from_matches():
    local = [
        {"gmail_message_id": "1", "account": ACCOUNT},
        {"gmail_message_id": "2", "account": "other-account@example.invalid"},
    ]
    sent = [
        {"gmail_message_id": "1", "account": ACCOUNT},
        {"gmail_message_id": "2", "account": "other-account@example.invalid"},
    ]
    report = reconcile.reconcile(local, sent, account=ACCOUNT)
    counts = report["counts"]
    assert counts["matched"] == 1
    assert counts["account_mismatch_local"] == 1
    assert counts["account_mismatch_sent"] == 1


def test_normalize_sent_observations_accepts_ids_and_objects():
    assert reconcile.normalize_sent_observations(["a", "b"]) == [
        {"gmail_message_id": "a"}, {"gmail_message_id": "b"}]
    wrapped = reconcile.normalize_sent_observations(
        {"messages": [{"id": "m1"}, {"gmail_message_id": "m2"}]})
    assert [row.get("id") or row.get("gmail_message_id") for row in wrapped] == ["m1", "m2"]


# ------------------------------------------------------------ intent lifecycle
def test_successful_send_records_confirmed_intent_and_ledger(conn, cfg, kb,
                                                             fixtures, seeded_apps):
    proc, gmail, msgs = _build(conn, cfg, kb, fixtures, ["01_recruiter_interest"])
    res = proc.process_message(msgs[0])
    assert res.sent is True and res.status == "sent"
    intent = conn.execute("SELECT * FROM send_intents").fetchone()
    assert intent is not None
    assert intent["state"] == "SENT_CONFIRMED"
    assert intent["account"] == cfg.account_email
    assert intent["thread_id"] == msgs[0].thread_id
    ledger = conn.execute("SELECT * FROM send_ledger").fetchone()
    assert ledger["gmail_message_id"] == intent["gmail_message_id"] == "sent_1"


def test_crash_after_send_is_unknown_and_reconcile_surfaces_it(conn, cfg, kb,
                                                               fixtures, seeded_apps):
    proc, gmail, msgs = _build(conn, cfg, kb, fixtures, ["01_recruiter_interest"],
                               gmail_cls=CrashAfterSendGmail)
    res = proc.process_message(msgs[0])
    assert res.sent is False
    assert res.status == "send_unknown"
    # The provider received exactly one attempt; nothing was retried.
    assert len(gmail.sent) == 1
    assert conn.execute("SELECT COUNT(*) c FROM send_ledger").fetchone()["c"] == 0
    intent = conn.execute("SELECT * FROM send_intents").fetchone()
    assert intent["state"] == "SEND_UNKNOWN"

    report = reconcile.report_from_db(conn, account=cfg.account_email)
    assert report["counts"]["pending_intents"] == 1
    assert report["pending_reconciliation"][0]["operation_id"] == intent["operation_id"]
    assert report["intent_states"] == {"SEND_UNKNOWN": 1}


def test_crash_then_replay_routes_to_review_without_second_send(conn, cfg, kb,
                                                                fixtures, seeded_apps):
    proc, gmail, msgs = _build(conn, cfg, kb, fixtures, ["01_recruiter_interest"],
                               gmail_cls=CrashAfterSendGmail)
    first = proc.process_message(msgs[0])
    assert first.status == "send_unknown"
    # Simulate an operator re-approving the same decision id (e.g. approval
    # replay after a crash). The recorded intent blocks any second send.
    intent = conn.execute("SELECT * FROM send_intents").fetchone()
    decision_id = intent["decision_id"]
    body = conn.execute("SELECT body FROM decisions WHERE id=?", (decision_id,)).fetchone()["body"]
    outcome = reconcile.guarded_send(
        conn, gmail, account=cfg.account_email, decision_id=decision_id,
        thread_id=msgs[0].thread_id, to_addr=msgs[0].from_addr,
        subject="Re: anything", body=body,
    )
    assert outcome["status"] == "reconciliation_required"
    assert outcome["state"] == "SEND_UNKNOWN"
    assert len(gmail.sent) == 1, "must never send twice after an ambiguous attempt"
    state = conn.execute(
        "SELECT state FROM send_intents WHERE operation_id=?",
        (intent["operation_id"],)).fetchone()["state"]
    assert state == "RECONCILIATION_REQUIRED"


def test_confirmed_intent_still_blocks_duplicate_send(conn, cfg, kb,
                                                      fixtures, seeded_apps):
    proc, gmail, msgs = _build(conn, cfg, kb, fixtures, ["01_recruiter_interest"])
    res = proc.process_message(msgs[0])
    assert res.status == "sent"
    intent = conn.execute("SELECT * FROM send_intents").fetchone()
    outcome = reconcile.guarded_send(
        conn, gmail, account=cfg.account_email, decision_id=intent["decision_id"],
        thread_id=msgs[0].thread_id, to_addr=msgs[0].from_addr,
        subject="Re: again", body="second body",
    )
    assert outcome["status"] == "reconciliation_required"
    assert outcome["state"] == "SENT_CONFIRMED"
    assert len(gmail.sent) == 1


def test_late_stop_blocks_before_any_intent_or_send(conn, cfg, kb, fixtures,
                                                    seeded_apps):
    proc, gmail, msgs = _build(conn, cfg, kb, fixtures, ["01_recruiter_interest"])
    cfg.stop_file.write_text("STOP", encoding="utf-8")
    res = proc.process_message(msgs[0])
    assert res.sent is False
    assert len(gmail.sent) == 0
    assert conn.execute("SELECT COUNT(*) c FROM send_intents").fetchone()["c"] == 0
    assert conn.execute("SELECT COUNT(*) c FROM send_ledger").fetchone()["c"] == 0


def test_paused_blocks_before_any_intent_or_send(conn, cfg, kb, fixtures,
                                                 seeded_apps):
    proc, gmail, msgs = _build(conn, cfg, kb, fixtures, ["01_recruiter_interest"])
    kv_set(conn, "paused", "1")
    res = proc.process_message(msgs[0])
    assert res.sent is False
    assert len(gmail.sent) == 0
    assert conn.execute("SELECT COUNT(*) c FROM send_intents").fetchone()["c"] == 0


def test_injected_message_produces_zero_intents_and_zero_sends(conn, cfg, kb,
                                                               all_fixtures, seeded_apps):
    fixtures = {f["name"]: f for f in all_fixtures}
    injected = [n for n in fixtures if "inject" in n.lower()]
    assert injected, "expected at least one injection fixture"
    proc, gmail, msgs = _build(conn, cfg, kb, fixtures, [injected[0]])
    res = proc.process_message(msgs[0])
    assert res.sent is False
    assert len(gmail.sent) == 0
    assert conn.execute("SELECT COUNT(*) c FROM send_intents").fetchone()["c"] == 0


def test_report_from_db_flags_confirmed_intent_missing_from_ledger(conn, cfg, kb):
    # Send succeeded and the intent was confirmed, but the ledger row was lost.
    op = reconcile.operation_id(cfg.account_email, 99, "thread-x")
    reconcile.begin_intent(
        conn, operation_id=op, decision_id=99, account=cfg.account_email,
        thread_id="thread-x", to_addr="recruiter@acme.example",
        subject="Re: role", body_hash="h", now=10.0,
    )
    reconcile.complete_intent(conn, op, "gmail-msg-99", now=11.0)
    report = reconcile.report_from_db(conn, account=cfg.account_email)
    assert report["counts"]["confirmed_intents_missing_from_ledger"] == 1
    assert report["confirmed_intents_missing_from_ledger"][0]["gmail_message_id"] == "gmail-msg-99"
