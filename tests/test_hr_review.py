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
