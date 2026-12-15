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


def _app(conn, company, title="AI Engineer"):
    from gmail_handler.matching import norm_company
    conn.execute(
        "INSERT INTO applications (row_hash, company, company_norm, title, status, applied_at, imported_at) "
        "VALUES (?,?,?,?,'submitted',?,?)",
        (f"h-{company}", company, norm_company(company), title, 0, 0))
    conn.commit()
    return conn.execute("SELECT id FROM applications WHERE company=?", (company,)).fetchone()["id"]


def test_link_threads_sets_application_id(conn):
    from gmail_handler.ingest import link_threads
    app_id = _app(conn, "Scaled Cognition")
    rows = [_row("talent@scaledcognition.com", "Update on your application to Scaled Cognition",
                 "Thank you for applying for the Forward Deployed Engineer role at Scaled Cognition")]
    record_sweep(conn, rows)
    linked = link_threads(conn)
    assert linked == 1
    got = conn.execute("SELECT application_id FROM threads").fetchone()["application_id"]
    assert got == app_id


def test_mark_outbound_sets_last_outbound(conn):
    from gmail_handler.ingest import mark_outbound
    rows = [_row("priya.raman@stripe.com", "Interview invitation",
                 "We would like to schedule an interview")]
    record_sweep(conn, rows)
    conn.execute(
        "INSERT INTO decisions (idempotency_key, message_id, thread_id, category, action, "
        "confidence, reasons, status, created_at, updated_at) "
        "VALUES ('k2','m2','t2','interview_invitation','reply',1.0,'[]','sent',0,0)")
    conn.execute(
        "INSERT INTO send_ledger (decision_id, sent_at, to_addr, thread_id, gmail_message_id, "
        "subject, body_hash) VALUES (1, 1700000000, 'priya.raman@stripe.com','','','Re: x','h')")
    conn.commit()
    assert mark_outbound(conn) == 1
    lo = conn.execute("SELECT last_outbound FROM threads").fetchone()["last_outbound"]
    assert lo == 1700000000


def test_followup_rejection_guard():
    from gmail_handler.followup import looks_like_rejection
    assert looks_like_rejection("Update on your application to Scaled Cognition")
    assert looks_like_rejection("Clayco Update - Integrations Engineer")
    assert looks_like_rejection("N-iX - updates on application of Kazi Musharraf")
    assert not looks_like_rejection("Interview invitation — Senior AI Engineer")
    assert not looks_like_rejection("Thank you for applying to Acme")
