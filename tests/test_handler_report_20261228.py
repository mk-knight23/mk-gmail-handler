"""Tests for the read-only handler status report (scripts/ops/handler_report.py)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from gmail_handler.db import init_db  # noqa: E402

SCRIPT = ROOT / "scripts" / "ops" / "handler_report.py"
spec = importlib.util.spec_from_file_location("handler_report", SCRIPT)
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)

NOW = 1_790_000_000.0
DAY = 86400.0


def _insert_decision(conn, idem, status, category, created_at, *, attempts=None,
                     last_attempt_at=None, reasons=None, action="send") -> int:
    cur = conn.execute(
        """INSERT INTO decisions
           (idempotency_key, message_id, thread_id, category, action, confidence,
            reasons, status, created_at, updated_at, attempts, last_attempt_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (idem, idem, f"t-{idem}", category, action, 0.9,
         json.dumps(reasons or []), status, created_at, created_at,
         attempts, last_attempt_at),
    )
    return int(cur.lastrowid)


def _seed(db_path: Path) -> None:
    conn = init_db(db_path)
    d1 = _insert_decision(conn, "d1", "sent", "recruiter_reply", NOW - 3600,
                          attempts=1, last_attempt_at=NOW - 3600)
    d2 = _insert_decision(conn, "d2", "sent", "recruiter_reply", NOW - 7200,
                          attempts=1, last_attempt_at=NOW - 7200)
    _insert_decision(conn, "d3", "failed", "recruiter_reply", NOW - 1800,
                     attempts=3, last_attempt_at=NOW - 900,
                     reasons=["timeout while sending"])
    _insert_decision(conn, "d4", "failed", "status_update", NOW - 10 * DAY,
                     attempts=2, last_attempt_at=NOW - 9 * DAY,
                     reasons=["smtp 550 mailbox unavailable"])
    _insert_decision(conn, "d5", "skipped", "spam", NOW - 600)
    _insert_decision(conn, "d6", "sending", "interview_invitation", NOW - 60,
                     attempts=1, last_attempt_at=NOW - 60)
    _insert_decision(conn, "d7", "failed", "recruiter_reply", NOW - 100,
                     attempts=0, last_attempt_at=None, reasons=None)
    _insert_decision(conn, "d8", "sent", "recruiter_reply", NOW - 365 * DAY,
                     attempts=1, last_attempt_at=NOW - 365 * DAY)

    # raw (non-JSON) reasons on d7 to exercise tolerant parsing
    conn.execute("UPDATE decisions SET reasons=? WHERE idempotency_key='d7'",
                 ("plain text failure reason",))

    for did, sent_at in ((d1, NOW - 3600), (d2, NOW - 7200),
                         (None, NOW - 3 * DAY), (None, NOW - 10 * DAY)):
        conn.execute(
            "INSERT INTO send_ledger (decision_id, sent_at, to_addr, thread_id, subject)"
            " VALUES (?,?,?,?,?)",
            (did, sent_at, "jane.doe@brightloop.io", "", "Re: role"),
        )

    conn.execute("INSERT INTO companies (name, name_norm, domain, created_at)"
                 " VALUES ('Acme','acme','acme.example',?)", (NOW,))

    conn.execute(
        "INSERT INTO threads (id, subject, first_seen, last_inbound, last_outbound,"
        " status) VALUES ('t-open','Re: interview',?,?,NULL,'open')",
        (NOW - 7200, NOW - 1800),
    )
    conn.execute(
        "INSERT INTO threads (id, subject, first_seen, last_inbound, last_outbound,"
        " status) VALUES ('t-robot','auto',?,?,NULL,'open')",
        (NOW - 7200, NOW - 1700),
    )
    conn.execute(
        "INSERT INTO threads (id, subject, first_seen, last_inbound, last_outbound,"
        " status, closed_reason) VALUES ('t-closed','done',?,?,NULL,'closed','rejection')",
        (NOW - 7200, NOW - 1700),
    )
    conn.execute(
        "INSERT INTO messages (id, thread_id, direction, from_addr, subject,"
        " received_at, category) VALUES ('m-open','t-open','in','jane.doe@brightloop.io',"
        " 'Re: interview', ?, 'interview_invitation')", (NOW - 1800,)
    )
    conn.execute(
        "INSERT INTO messages (id, thread_id, direction, from_addr, subject,"
        " received_at, category) VALUES ('m-robot','t-robot','in',"
        " 'noreply@acme.example','auto',?, 'recruiter_reply')", (NOW - 1700,)
    )
    conn.execute(
        "INSERT INTO messages (id, thread_id, direction, from_addr, subject,"
        " received_at, category) VALUES ('m-closed','t-closed','in',"
        " 'jane.doe@brightloop.io','done',?, 'rejection')", (NOW - 1700,)
    )

    conn.execute("INSERT INTO kv (key,value) VALUES ('paused','1')")
    conn.execute("INSERT INTO kv (key,value) VALUES ('last_run_at',?)",
                 (str(NOW - 100),))
    conn.execute("INSERT INTO kv (key,value) VALUES ('last_run_error','smtp boom')")
    conn.execute("INSERT INTO kv (key,value) VALUES ('mode_override','draft')")
    conn.commit()
    conn.close()


@pytest.fixture
def seeded_db(tmp_path):
    db = tmp_path / "seeded.db"
    _seed(db)
    return db


# ------------------------------------------------------------- happy path
def test_report_counts_and_json_shape(seeded_db):
    rep = report.build_report(seeded_db, days=7, now=NOW)

    assert rep["db_state"] == "ok"
    assert rep["window_days"] == 7
    assert rep["window"]["since"] == pytest.approx(NOW - 7 * DAY)

    dec = rep["decisions"]
    assert dec["total_all"] == 8
    assert dec["in_window"] == 6
    assert dec["by_status"] == {"sent": 2, "failed": 2, "skipped": 1, "sending": 1}
    assert dec["by_category"]["recruiter_reply"] == 4
    assert "status_update" not in dec["by_category"]
    assert dec["by_category"]["spam"] == 1

    assert rep["tables"] == {"messages": 3, "threads": 3,
                             "companies": 1, "recruiters": 0}
    assert rep["kv"]["paused"] == "1"
    assert rep["kv"]["last_error"] == "smtp boom"
    assert rep["kv"]["mode_override"] == "draft"
    assert rep["kv"]["last_run"] is not None

    # JSON round-trip must be lossless
    assert json.loads(json.dumps(rep, default=str))["decisions"]["in_window"] == 6


def test_top_categories_capped_and_sorted(seeded_db):
    rep = report.build_report(seeded_db, days=7, now=NOW)
    top = rep["top_categories"]
    assert len(top) <= 5
    counts = [t["count"] for t in top]
    assert counts == sorted(counts, reverse=True)
    assert top[0] == {"category": "recruiter_reply", "count": 4}


def test_failed_decisions_expose_attempts_and_reasons(seeded_db):
    rep = report.build_report(seeded_db, days=7, now=NOW)
    failed = rep["failed"]
    assert failed["total"] == 3
    assert failed["in_window"] == 2
    rows = {r["idempotency_key"]: r for r in failed["rows"]}
    assert set(rows) == {"d3", "d4", "d7"}
    assert rows["d3"]["attempts"] == 3
    assert rows["d3"]["last_attempt_at"] == pytest.approx(NOW - 900)
    assert rows["d3"]["reason"] == "timeout while sending"
    assert rows["d4"]["attempts"] == 2
    assert rows["d4"]["last_attempt_at"] == pytest.approx(NOW - 9 * DAY)
    assert "smtp 550" in rows["d4"]["reason"]
    assert rows["d7"]["attempts"] == 0
    assert rows["d7"]["last_attempt_at"] is None
    assert rows["d7"]["reason"] == "plain text failure reason"
    # newest failed attempt first
    assert [r["idempotency_key"] for r in failed["rows"]][0] == "d3"


def test_send_ledger_window_and_last_24h(seeded_db):
    rep = report.build_report(seeded_db, days=7, now=NOW)
    led = rep["send_ledger"]
    assert led["total_all"] == 4
    assert led["window"] == 3
    assert led["last_24h"] == 2


def test_awaiting_reply_threads_are_listed(seeded_db):
    rep = report.build_report(seeded_db, days=7, now=NOW)
    aw = rep["awaiting_reply"]
    assert aw["count"] == 1
    assert [t["id"] for t in aw["threads"]] == ["t-open"]
    assert aw["threads"][0]["counterpart"] == "jane.doe@brightloop.io"
    assert aw["threads"][0]["category"] == "interview_invitation"


def test_days_flag_changes_window(seeded_db):
    rep = report.build_report(seeded_db, days=1, now=NOW)
    # 1-day window keeps d1..d3 and d5..d7; d4 (-10d) and d8 (-365d) drop out
    assert rep["decisions"]["in_window"] == 6
    assert rep["send_ledger"]["window"] == 2


# ------------------------------------------------------- degraded inputs
def test_missing_db_degrades_to_unknown(tmp_path):
    rep = report.build_report(tmp_path / "nope.db", days=7, now=NOW)
    assert rep["db_state"] == "missing"
    assert rep["decisions"]["total_all"] == "unknown"
    assert rep["decisions"]["by_status"] == {}
    assert rep["send_ledger"]["window"] == "unknown"
    assert rep["tables"]["messages"] == "unknown"
    assert rep["kv"]["paused"] == "unknown"
    assert rep["awaiting_reply"]["count"] == "unknown"
    assert rep["failed"]["rows"] == []
    text = report.render_text(rep)
    assert "missing" in text and "unknown" in text


def test_corrupt_db_never_raises(tmp_path):
    bad = tmp_path / "corrupt.db"
    bad.write_bytes(b"this is definitely not a sqlite database file")
    rep = report.build_report(bad, days=7, now=NOW)
    assert rep["db_state"] == "unreadable"
    assert rep["decisions"]["total_all"] == "unknown"
    assert rep["tables"]["threads"] == "unknown"
    assert report.render_text(rep)  # renders without raising


def test_empty_db_without_tables_is_tolerated(tmp_path):
    empty = tmp_path / "empty.db"
    sqlite3.connect(empty).close()
    rep = report.build_report(empty, days=7, now=NOW)
    assert rep["db_state"] == "ok"
    for name in ("messages", "threads", "companies", "recruiters"):
        assert rep["tables"][name] == "unknown"
    assert rep["decisions"]["by_status"] == {}
    assert rep["decisions"]["total_all"] == "unknown"
    assert rep["kv"]["paused"] == "unknown"
    assert rep["top_categories"] == []
    assert report.render_text(rep)


def test_old_schema_missing_columns_degrades_to_unknown(tmp_path):
    old = tmp_path / "old.db"
    conn = sqlite3.connect(old)
    conn.executescript(
        """
        CREATE TABLE kv (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE decisions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            idempotency_key TEXT UNIQUE,
            category TEXT,
            action TEXT,
            reasons TEXT,
            status TEXT,
            created_at REAL NOT NULL
        );
        INSERT INTO kv(key,value) VALUES ('paused','1'), ('last_run','123');
        """
    )
    conn.executemany(
        "INSERT INTO decisions(idempotency_key, category, action, reasons, status,"
        " created_at) VALUES (?,?,?,?,?,?)",
        [("old1", "recruiter_reply", "send", '["legacy failure"]', "failed", NOW - 100),
         ("old2", "recruiter_reply", "send", "[]", "sent", NOW - 200)],
    )
    conn.commit()
    conn.close()

    rep = report.build_report(old, days=7, now=NOW)
    assert rep["db_state"] == "ok"
    assert rep["decisions"]["by_status"] == {"failed": 1, "sent": 1}
    assert rep["decisions"]["by_category"] == {"recruiter_reply": 2}
    row = rep["failed"]["rows"][0]
    assert row["attempts"] == "unknown"
    assert row["last_attempt_at"] == "unknown"
    assert row["reason"] == "legacy failure"
    # last_run alias from older snapshots
    assert rep["kv"]["last_run"] == "123"
    # send_ledger/threads absent -> unknown, never a raise
    assert rep["send_ledger"]["window"] == "unknown"
    assert rep["awaiting_reply"]["count"] == "unknown"
    assert report.render_text(rep)


# ------------------------------------------------------------ read-only
def _fingerprint(path: Path) -> tuple[int, int, str]:
    st = path.stat()
    return (st.st_size, st.st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())


def test_report_does_not_modify_db(seeded_db):
    before = _fingerprint(seeded_db)
    entries_before = sorted(os.listdir(seeded_db.parent))

    rep = report.build_report(seeded_db, days=7, now=time.time())
    assert rep["decisions"]["total_all"] == 8
    report.render_text(rep)

    assert _fingerprint(seeded_db) == before
    assert sorted(os.listdir(seeded_db.parent)) == entries_before


def test_readonly_connection_rejects_writes(seeded_db):
    conn = report.connect_readonly(seeded_db)
    assert conn is not None
    try:
        with pytest.raises(sqlite3.Error):
            conn.execute("INSERT INTO kv(key,value) VALUES ('x','y')")
    finally:
        conn.close()


# ------------------------------------------------------------------- cli
def test_cli_json_text_and_no_mutation(seeded_db):
    before = _fingerprint(seeded_db)
    entries_before = sorted(os.listdir(seeded_db.parent))

    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--db", str(seeded_db), "--json", "--days", "7"],
        capture_output=True, text=True, cwd=str(ROOT), timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["db_state"] == "ok"
    # CLI uses wall-clock time, so only wall-clock-independent totals are fixed
    assert data["decisions"]["total_all"] == 8
    assert data["failed"]["total"] == 3
    assert data["send_ledger"]["total_all"] == 4
    assert data["awaiting_reply"]["count"] == 1
    assert data["tables"]["messages"] == 3
    assert set(data) >= {
        "db_path", "decisions", "failed", "send_ledger", "awaiting_reply",
        "tables", "kv", "top_categories", "window_days", "window", "db_state",
    }

    text = subprocess.run(
        [sys.executable, str(SCRIPT), "--db", str(seeded_db)],
        capture_output=True, text=True, cwd=str(ROOT), timeout=60,
    )
    assert text.returncode == 0, text.stderr
    assert "Decisions" in text.stdout
    assert "Failed decisions" in text.stdout
    assert "Send ledger" in text.stdout
    assert "Awaiting reply" in text.stdout
    assert "Table sizes" in text.stdout
    assert "KV state" in text.stdout

    assert _fingerprint(seeded_db) == before
    assert sorted(os.listdir(seeded_db.parent)) == entries_before


def test_cli_missing_db_exits_zero(tmp_path):
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--db", str(tmp_path / "absent.db"), "--json"],
        capture_output=True, text=True, cwd=str(ROOT), timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["db_state"] == "missing"
