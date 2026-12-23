import sqlite3

from gmail_handler.db import init_db
from gmail_handler.hr_review import review


def test_suppress_and_redact(tmp_path):
    hr = sqlite3.connect(":memory:")
    hr.executescript("""CREATE TABLE contacts(id,email,status);CREATE TABLE email_logs(contact_id,status);
    INSERT INTO contacts VALUES(1,'person@example.org','contacted');""")
    db = init_db(tmp_path / "test.sqlite")
    db.executescript("""INSERT INTO applications(id,row_hash,status,imported_at) VALUES(1,'opaque','submitted',1);
    INSERT INTO threads(id,application_id,first_seen,last_outbound,match_confidence) VALUES('private',1,1,10,.97);
    INSERT INTO messages(id,thread_id,direction,from_addr,received_at,category)
    VALUES('m','private','in','person@example.org',2,'recruiter_interest');""")
    result = review(hr, db, 500000)
    assert (
        len(result["review"]) == 1
        and "person@" not in str(result)
        and "private" not in str(result)
    )
    assert not review(hr, db, 100)["review"]
    for state in ("responded", "not_interested", "archived", "new"):
        hr.execute("UPDATE contacts SET status=?", (state,))
        assert not review(hr, db, 500000)["review"]
    hr.execute("UPDATE contacts SET status='contacted'")
    hr.execute("INSERT INTO email_logs VALUES(1,'bounced')")
    assert not review(hr, db, 500000)["review"]
    hr.execute("DELETE FROM email_logs")
    db.execute("UPDATE messages SET received_at=12")
    assert not review(hr, db, 500000)["review"]
    db.execute("UPDATE messages SET received_at=2")
    db.execute("INSERT INTO blocks(value,created_at) VALUES('example.org',1)")
    assert not review(hr, db, 500000)["review"]
    db.close()
    hr.close()


def test_handler_only_requires_sent_proof_and_respects_timing(tmp_path):
    db = init_db(tmp_path / "pilot.sqlite")
    db.executescript("""
    INSERT INTO applications(id,row_hash,status,imported_at) VALUES(1,'opaque','submitted',1);
    INSERT INTO threads(id,subject,application_id,first_seen,last_outbound,match_confidence)
        VALUES('private','AI Engineer',1,1,10,.97);
    INSERT INTO messages(id,thread_id,direction,from_addr,received_at,category)
        VALUES('m','private','in','person@example.org',2,'recruiter_interest');
    """)
    assert not review(None, db, 500000)["review"]
    db.execute("""INSERT INTO send_ledger(sent_at,to_addr,subject,gmail_message_id)
        VALUES(10,'person@example.org','Re: AI Engineer','sent-id')""")
    policy = {"followup.first_after_hours": 120, "followup.min_gap_hours": 168}

    def check(now=500000):
        return review(None, db, now, policy=policy)["review"]

    assert not check(432009)
    first = check(432010)[0]
    assert first == check()[0]
    assert first["due_utc"] == "1970-01-06T00:00:10+00:00"
    assert first["preview"] and first["requires_review"]
    assert "person@" not in str(first) and "private" not in str(first)
    db.execute(
        "INSERT INTO followups(thread_id,status,created_at) VALUES('private','due',1)"
    )
    assert not check()
    db.execute("UPDATE followups SET status='cancelled'")
    db.execute("UPDATE threads SET followups_sent=1")
    assert not check()
    assert check(604810)[0]["task_id"] != first["task_id"]
    db.execute("UPDATE messages SET snippet='Please do not contact me again'")
    assert not check(604810)
    db.execute("UPDATE messages SET snippet=''")
    db.execute("UPDATE threads SET followups_sent=2")
    assert not check(999999)
    db.close()


def test_hr_suppression_cannot_be_overridden_by_sent_mail(tmp_path):
    db = init_db(tmp_path / "pilot.sqlite")
    db.executescript("""
    INSERT INTO applications(id,row_hash,status,imported_at) VALUES(1,'opaque','submitted',1);
    INSERT INTO threads(id,subject,application_id,first_seen,last_outbound,match_confidence)
        VALUES('private','AI Engineer',1,1,10,.97);
    INSERT INTO messages(id,thread_id,direction,from_addr,received_at,category)
        VALUES('m','private','in','person@example.org',2,'recruiter_interest');
    INSERT INTO send_ledger(sent_at,to_addr,subject,gmail_message_id)
        VALUES(10,'person@example.org','Re: AI Engineer','sent-id');
    """)
    hr = sqlite3.connect(":memory:")
    hr.executescript("""CREATE TABLE contacts(id,email,status);CREATE TABLE email_logs(contact_id,status);
    INSERT INTO contacts VALUES(1,'person@example.org','contacted'),(2,'PERSON@example.org','archived');""")
    assert not review(hr, db, 500000)["review"]
    hr.execute("DELETE FROM contacts WHERE id=2")
    assert review(hr, db, 500000)["review"]
    db.execute(
        "INSERT INTO decisions(idempotency_key,thread_id,status,created_at) VALUES('d','private','drafted',1)"
    )
    assert not review(hr, db, 500000)["review"]
    assert not review(None, db, 500000, policy={"followup.enabled": False})["review"]
    db.close()
    hr.close()
