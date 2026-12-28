"""Tests for failed-decision retry backoff and Gmail thread-id capture."""

from __future__ import annotations

import importlib.util
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

spec = importlib.util.spec_from_file_location(
    "hourly_scan", ROOT / "scripts" / "ops" / "hourly_scan.py")
hourly = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hourly)


def _insert_failed(conn, idem: str, attempts: int, last_at: float | None) -> None:
    conn.execute(
        """INSERT INTO decisions
           (idempotency_key, message_id, thread_id, category, action, confidence,
            reasons, status, created_at, updated_at, attempts, last_attempt_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (idem, idem, idem, "recruiter_reply", "send", 0.9, "[]", "failed",
         last_at or time.time(), last_at, attempts, last_at),
    )
    conn.commit()


def test_backoff_skips_exhausted_attempts_within_24h(conn):
    now = time.time()
    _insert_failed(conn, "idem-exhausted", 3, now - 3600)
    assert hourly.failed_retry_skip_reason(conn, "idem-exhausted", now=now)


def test_backoff_allows_old_exhausted_attempts(conn):
    now = time.time()
    _insert_failed(conn, "idem-old", 3, now - 25 * 3600)
    assert hourly.failed_retry_skip_reason(conn, "idem-old", now=now) == ""


def test_backoff_skips_recent_attempt_within_cooldown(conn):
    now = time.time()
    _insert_failed(conn, "idem-recent", 1, now - 3600)
    reason = hourly.failed_retry_skip_reason(conn, "idem-recent", now=now)
    assert "backoff" in reason


def test_backoff_allows_retry_after_cooldown(conn):
    now = time.time()
    _insert_failed(conn, "idem-cooled", 1, now - 7 * 3600)
    assert hourly.failed_retry_skip_reason(conn, "idem-cooled", now=now) == ""


def test_backoff_ignores_missing_and_non_failed(conn):
    now = time.time()
    assert hourly.failed_retry_skip_reason(conn, "does-not-exist", now=now) == ""
    conn.execute(
        """INSERT INTO decisions
           (idempotency_key, message_id, thread_id, category, action, confidence,
            reasons, status, created_at, updated_at, attempts, last_attempt_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        ("idem-sent", "idem-sent", "idem-sent", "recruiter_reply", "send", 0.9,
         "[]", "sent", now, now, 0, now),
    )
    assert hourly.failed_retry_skip_reason(conn, "idem-sent", now=now) == ""


def test_decisions_attempt_columns_exist_after_init(conn):
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(decisions)")}
    assert {"attempts", "last_attempt_at"} <= cols


def test_extract_thread_id_from_inbox_and_sent_urls():
    from gmail_handler.google.browser_mail import extract_thread_id

    tid = "FMfcgzGxRxLkAbCdEf123"
    assert extract_thread_id(
        f"https://mail.google.com/mail/u/0/#inbox/{tid}") == tid
    assert extract_thread_id(
        f"https://mail.google.com/mail/u/0/#sent/{tid}") == tid
    assert extract_thread_id(
        f"https://mail.google.com/mail/u/0/#all/{tid}") == tid
    assert extract_thread_id(
        "https://mail.google.com/mail/u/0/#inbox") is None
    assert extract_thread_id(
        "https://mail.google.com/mail/u/0/#search/from%3Aa%40b.com") is None
    assert extract_thread_id("https://example.com/not-gmail") is None
    assert extract_thread_id("") is None
    assert extract_thread_id(None) is None


def test_send_result_gmail_message_id_defaults_to_none():
    from gmail_handler.google.browser_mail import SendResult

    r = SendResult(True, "sent", "a@b.com", "Re: hi", "confirmed")
    assert r.gmail_message_id is None
    r2 = SendResult(True, "sent", "a@b.com", "Re: hi", "confirmed", "tid123")
    assert r2.gmail_message_id == "tid123"
