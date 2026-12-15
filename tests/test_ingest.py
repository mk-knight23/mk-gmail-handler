"""Ingest: sweep rows -> messages/threads tables + awaiting-reply triage."""

from __future__ import annotations

from gmail_handler.ingest import awaiting_reply_threads, message_id, record_sweep, thread_id


def _row(email, subject, snippet="", when="Mon, 15 Dec 2026, 10:00"):
    return {"email": email, "subject": subject, "snippet": snippet,
            "date": when, "name": "", "unread": True}


def test_record_sweep_persists_messages_and_threads(conn):
    rows = [
        _row("no-reply@ashbyhq.com", "Thank you for applying to Acme", "Thanks for applying"),
        _row("priya.raman@stripe.com", "Interview invitation",
             "We would like to schedule an interview with you"),
    ]
    out = record_sweep(conn, rows)
    assert out["messages_new"] == 2
    assert out["threads"] == 2
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM threads").fetchone()[0] == 2


def test_record_sweep_is_idempotent(conn):
    rows = [_row("no-reply@ashbyhq.com", "Thank you for applying to Acme", "Thanks for applying")]
    record_sweep(conn, rows)
    again = record_sweep(conn, rows)
    assert again["messages_new"] == 0
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 1


def test_message_id_is_stable_and_thread_keyed(conn):
    a = message_id("A@B.com", "Re: Hello", "Mon, 15 Dec 2026, 10:00")
    b = message_id("a@b.com", "hello", "Mon, 15 Dec 2026, 10:00")
    assert a == b
    assert thread_id("Re: Hello", "A@B.com") == thread_id("Hello", "a@b.com")


def test_robot_receipts_are_not_awaiting_reply(conn):
    rows = [_row("no-reply@ashbyhq.com", "Thank you for applying to Acme", "Thanks for applying")]
    record_sweep(conn, rows)
    assert awaiting_reply_threads(conn) == []


def test_human_interview_invite_is_awaiting_reply(conn):
    rows = [_row("priya.raman@stripe.com", "Interview invitation",
                 "We would like to schedule an interview with you")]
    record_sweep(conn, rows)
    out = awaiting_reply_threads(conn)
    assert len(out) == 1
    assert out[0]["counterpart"] == "priya.raman@stripe.com"
    assert out[0]["category"] == "interview_invitation"


def test_already_replied_sender_is_not_awaiting(conn):
    rows = [_row("priya.raman@stripe.com", "Interview invitation",
                 "We would like to schedule an interview with you")]
    record_sweep(conn, rows)
    conn.execute(
        """INSERT INTO decisions (idempotency_key, message_id, thread_id, category, action,
                                  confidence, reasons, status, created_at, updated_at)
           VALUES ('k1','m1','t1','interview_invitation','reply',1.0,'[]','sent',0,0)"""
    )
    conn.execute(
        """INSERT INTO send_ledger (decision_id, sent_at, to_addr, thread_id,
                                    gmail_message_id, subject, body_hash)
           VALUES (1, 0, 'priya.raman@stripe.com', '', '', 'Re: Interview invitation', 'h')"""
    )
    conn.commit()
    assert awaiting_reply_threads(conn) == []


def test_rejection_closes_the_thread(conn):
    rows = [_row("recruiter@acme.com", "Your application to Acme",
                 "Unfortunately we have decided not to move forward with your application")]
    out = record_sweep(conn, rows)
    assert out["closed"] >= 1
    row = conn.execute("SELECT status, closed_reason FROM threads").fetchone()
    assert row["status"] == "closed"
    assert row["closed_reason"] == "rejection"


def test_open_thread_stays_open(conn):
    rows = [_row("priya.raman@stripe.com", "Interview invitation",
                 "We would like to schedule an interview with you")]
    out = record_sweep(conn, rows)
    assert out["closed"] == 0
    assert conn.execute("SELECT status FROM threads").fetchone()["status"] == "open"
