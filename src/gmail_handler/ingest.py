"""Persist inbox rows into the `messages` and `threads` tables.

The hourly job classified mail and wrote `decisions`, but never filled the
conversation tables — so the database could not answer "which threads are
open, and do we owe a reply?".  This module is that missing link: a sweep of
inbox rows becomes durable thread + message state.

Idempotent: message ids are derived from (sender, subject, date), so
re-scanning the same mailbox inserts nothing new.
"""

from __future__ import annotations

import hashlib
import time

from .classify import classify
from .textutil import html_to_text
from .threads import normalise_subject, parse_date, thread_key

_LABEL_PREFIX = "Recruit/"


def message_id(email: str, subject: str, date: str) -> str:
    raw = f"{(email or '').lower()}|{normalise_subject(subject)}|{(date or '').strip()}"
    return hashlib.sha256(raw.encode()).hexdigest()[:20]


def thread_id(subject: str, email: str) -> str:
    return hashlib.sha256(thread_key(subject, email).encode()).hexdigest()[:16]


def record_sweep(conn, rows: list[dict], *, now: float | None = None) -> dict:
    """Insert inbox rows into messages/threads. Returns counts."""
    now = now or time.time()
    new_messages = 0
    touched_threads: dict[str, dict] = {}

    for r in rows:
        email = (r.get("email") or "").strip()
        subject = (r.get("subject") or "").strip()
        date = (r.get("date") or "").strip()
        mid = message_id(email, subject, date)

        dt = parse_date(date)
        received_at = dt.timestamp() if dt else now

        c = classify(subject=subject, body=r.get("snippet", "") or "", from_addr=email)

        cur = conn.execute(
            """INSERT OR IGNORE INTO messages
               (id, thread_id, direction, from_addr, from_name, subject, received_at,
                snippet, has_attachment, category, confidence, processed_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (mid, thread_id(subject, email), "in", email, r.get("name") or "",
             subject, received_at, html_to_text(r.get("snippet") or "")[:500],
             1 if r.get("attach") else 0, c.category, float(getattr(c, "confidence", 0) or 0),
             now),
        )
        if cur.rowcount:
            new_messages += 1

        tkey = thread_id(subject, email)
        t = touched_threads.setdefault(tkey, {
            "subject": normalise_subject(subject) or subject,
            "first": received_at, "last_in": received_at,
        })
        t["first"] = min(t["first"], received_at)
        t["last_in"] = max(t["last_in"], received_at)

    for tkey, t in touched_threads.items():
        conn.execute(
            """INSERT INTO threads (id, subject, first_seen, last_inbound, status)
               VALUES (?,?,?,?,'open')
               ON CONFLICT(id) DO UPDATE SET
                   last_inbound = MAX(COALESCE(threads.last_inbound, 0), excluded.last_inbound),
                   first_seen   = MIN(threads.first_seen, excluded.first_seen)""",
            (tkey, t["subject"], t["first"], t["last_in"]),
        )

    conn.commit()
    closed = close_resolved_threads(conn)
    return {"messages_new": new_messages, "threads": len(touched_threads),
            "closed": closed}


# Categories that end a conversation — the thread stops being "open".
CLOSING_CATEGORIES = ("rejection", "offer")


def close_resolved_threads(conn) -> int:
    """Mark threads closed when their latest message is a rejection or an offer."""
    cur = conn.execute(
        """UPDATE threads
              SET status = 'closed', closed_reason = (
                  SELECT category FROM messages m
                   WHERE m.thread_id = threads.id
                   ORDER BY m.received_at DESC LIMIT 1)
            WHERE status = 'open'
              AND (
                  SELECT category FROM messages m
                   WHERE m.thread_id = threads.id
                   ORDER BY m.received_at DESC LIMIT 1
              ) IN (?, ?)""",
        CLOSING_CATEGORIES,
    )
    conn.commit()
    return cur.rowcount or 0


def awaiting_reply_threads(conn, limit: int = 20) -> list[dict]:
    """Open threads where a human asked something and we have not answered.

    A thread counts only if its latest message is from a human (not a robot
    address), carries a category that expects a reply, and that sender is not
    already in `send_ledger`.
    """
    from .reply_targeting import is_robot
    from .threads import NEEDS_REPLY

    rows = conn.execute(
        """SELECT t.id, t.subject, t.last_inbound, t.last_outbound,
                  m.from_addr AS counterpart, m.category, m.received_at
           FROM threads t
           JOIN messages m ON m.id = (
               SELECT id FROM messages WHERE thread_id = t.id
               ORDER BY received_at DESC LIMIT 1)
           WHERE t.status = 'open'"""
    ).fetchall()

    replied = {r[0].lower() for r in conn.execute("SELECT to_addr FROM send_ledger")}

    out: list[dict] = []
    for r in rows:
        d = dict(r)
        sender = (d.get("counterpart") or "").lower()
        robot = is_robot(sender)
        is_robot_addr = robot[0] if isinstance(robot, tuple) else bool(robot)
        if is_robot_addr or sender in replied:
            continue
        if (d.get("category") or "") not in NEEDS_REPLY:
            continue
        out.append(d)

    out.sort(key=lambda d: -(d.get("last_inbound") or 0))
    return out[:limit]


def link_threads(conn, *, limit: int | None = None) -> int:
    """Match open threads to submitted applications (sets threads.application_id)."""
    from .matching import match_message

    sql = ("SELECT t.id, t.subject FROM threads t "
           "WHERE t.application_id IS NULL")
    if limit:
        sql += f" LIMIT {int(limit)}"
    rows = conn.execute(sql).fetchall()

    linked = 0
    for t in rows:
        msg = conn.execute(
            "SELECT from_addr, from_name, subject, snippet FROM messages "
            "WHERE thread_id=? ORDER BY received_at DESC LIMIT 1", (t["id"],)
        ).fetchone()
        if not msg:
            continue
        m = match_message(conn, subject=msg["subject"] or "", body=msg["snippet"] or "",
                          from_addr=msg["from_addr"] or "", from_name=msg["from_name"] or "")
        if m.matched:
            import json as _json
            conn.execute(
                "UPDATE threads SET application_id=?, match_confidence=?, match_signals=? "
                "WHERE id=?",
                (m.application_id, float(m.confidence or 0),
                 _json.dumps(m.signals or []), t["id"]))
            linked += 1
    conn.commit()
    return linked


def mark_outbound(conn) -> int:
    """Set threads.last_outbound from send_ledger for threads we have replied to."""
    latest = {}
    for r in conn.execute("SELECT thread_id, from_addr FROM messages "
                          "ORDER BY received_at ASC"):
        latest[r["thread_id"]] = (r["from_addr"] or "").lower()

    sent: dict[str, float] = {}
    for r in conn.execute("SELECT to_addr, MAX(sent_at) m FROM send_ledger GROUP BY lower(to_addr)"):
        if r["to_addr"]:
            sent[(r["to_addr"] or "").lower()] = r["m"] or 0

    updated = 0
    for tid, addr in latest.items():
        if addr in sent:
            cur = conn.execute("UPDATE threads SET last_outbound=? WHERE id=? "
                               "AND (last_outbound IS NULL OR last_outbound < ?)",
                               (sent[addr], tid, sent[addr]))
            updated += cur.rowcount or 0
    conn.commit()
    return updated
