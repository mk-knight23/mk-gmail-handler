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


def _record_contact(conn, from_addr: str, from_name: str, company: str | None) -> int | None:
    """Upsert company + recruiter for a matched message; returns company_id."""
    from .matching import domain_of, get_company_id, upsert_recruiter

    company_id = None
    if company:
        company_id = get_company_id(conn, company, domain_of(from_addr))
    if from_addr:
        upsert_recruiter(conn, from_addr.lower(), from_name or "", company_id)
    return company_id


def record_sweep(conn, rows: list[dict], *, now: float | None = None) -> dict:
    """Insert inbox rows into messages/threads. Returns counts."""
    from .matching import match_message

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
               (id, thread_id, rfc_message_id, direction, from_addr, from_name, subject,
                received_at, snippet, has_attachment, category, confidence,
                injection_flag, processed_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (mid, thread_id(subject, email), f"sweep:{mid}", "in", email, r.get("name") or "",
             subject, received_at, html_to_text(r.get("snippet") or "")[:500],
             1 if r.get("attach") else 0, c.category, float(getattr(c, "confidence", 0) or 0),
             int(bool(getattr(c, "injection", False))), now),
        )
        if cur.rowcount:
            new_messages += 1

        company_id = None
        try:
            m = match_message(conn, subject=subject, body=r.get("snippet", "") or "",
                              from_addr=email, from_name=r.get("name", "") or "")
            if m.matched:
                company_id = _record_contact(conn, email, r.get("name", "") or "", m.company)
        except Exception:                                  # noqa: BLE001
            company_id = None

        tkey = thread_id(subject, email)
        t = touched_threads.setdefault(tkey, {
            "subject": normalise_subject(subject) or subject,
            "first": received_at, "last_in": received_at,
            "reopen": False, "company_id": None,
        })
        if company_id is not None and t.get("company_id") is None:
            t["company_id"] = company_id
        t["first"] = min(t["first"], received_at)
        t["last_in"] = max(t["last_in"], received_at)
        if c.category not in CLOSING_CATEGORIES:
            t["reopen"] = True

    for tkey, t in touched_threads.items():
        if t["reopen"]:
            conn.execute(
                """INSERT INTO threads (id, subject, first_seen, last_inbound, status, company_id)
                   VALUES (?,?,?,?,'open',?)
                   ON CONFLICT(id) DO UPDATE SET
                       last_inbound = MAX(COALESCE(threads.last_inbound, 0), excluded.last_inbound),
                       first_seen   = MIN(threads.first_seen, excluded.first_seen),
                       company_id   = COALESCE(threads.company_id, excluded.company_id),
                       status       = CASE
                           WHEN excluded.last_inbound > COALESCE(threads.last_inbound, 0)
                           THEN 'open'
                           ELSE threads.status
                       END,
                       closed_reason = CASE
                           WHEN excluded.last_inbound > COALESCE(threads.last_inbound, 0)
                           THEN NULL
                           ELSE threads.closed_reason
                       END""",
                (tkey, t["subject"], t["first"], t["last_in"], t.get("company_id")),
            )
        else:
            conn.execute(
                """INSERT INTO threads (id, subject, first_seen, last_inbound, status, company_id)
                   VALUES (?,?,?,?,'open',?)
                   ON CONFLICT(id) DO UPDATE SET
                       last_inbound = MAX(COALESCE(threads.last_inbound, 0), excluded.last_inbound),
                       first_seen   = MIN(threads.first_seen, excluded.first_seen),
                       company_id   = COALESCE(threads.company_id, excluded.company_id)""",
                (tkey, t["subject"], t["first"], t["last_in"], t.get("company_id")),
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
                  m.from_addr AS counterpart, m.category, m.received_at,
                  COALESCE(m.injection_flag, 0) AS injection_flag
           FROM threads t
           JOIN messages m ON m.id = (
               SELECT id FROM messages WHERE thread_id = t.id AND direction = 'in'
               ORDER BY received_at DESC LIMIT 1)
           WHERE t.status = 'open'"""
    ).fetchall()

    replied_threads: set[str] = set()
    replied_pairs: set[tuple[str, str]] = set()
    for r in conn.execute("SELECT thread_id, to_addr, subject FROM send_ledger"):
        tid_val = (r["thread_id"] or "").strip()
        if tid_val:
            replied_threads.add(tid_val)
        addr_val = (r["to_addr"] or "").strip().lower()
        subj_val = normalise_subject(r["subject"] or "")
        if addr_val and subj_val:
            replied_pairs.add((addr_val, subj_val))

    out: list[dict] = []
    for r in rows:
        d = dict(r)
        if d.get("injection_flag"):
            continue
        sender = (d.get("counterpart") or "").lower()
        robot = is_robot(sender)
        is_robot_addr = robot[0] if isinstance(robot, tuple) else bool(robot)
        if is_robot_addr:
            continue
        last_out = d.get("last_outbound")
        received_at = d.get("received_at") or 0
        # A new inbound message after our last outbound reply reopens the thread for reply.
        if last_out is not None and received_at > last_out:
            pass
        else:
            subj_norm = normalise_subject(d.get("subject") or "")
            if d["id"] in replied_threads or (sender, subj_norm) in replied_pairs:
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
            company_id = None
            try:
                company_id = _record_contact(conn, msg["from_addr"] or "",
                                             msg["from_name"] or "", m.company)
            except Exception:                              # noqa: BLE001
                company_id = None
            conn.execute(
                "UPDATE threads SET application_id=?, match_confidence=?, match_signals=?, "
                "company_id=COALESCE(company_id, ?) WHERE id=?",
                (m.application_id, float(m.confidence or 0),
                 _json.dumps(m.signals or []), company_id, t["id"]))
            linked += 1
    conn.commit()
    return linked


def mark_outbound(conn) -> int:
    """Set threads.last_outbound from send_ledger for matching threads."""
    threads_by_id: dict[str, tuple[str, str]] = {}
    threads_by_sender: dict[str, list[str]] = {}
    threads_by_pair: dict[tuple[str, str], list[str]] = {}
    for r in conn.execute(
        """SELECT t.id AS thread_id, t.subject AS thread_subject, m.from_addr
           FROM threads t
           JOIN messages m ON m.id = (
               SELECT id FROM messages WHERE thread_id = t.id AND direction = 'in'
               ORDER BY received_at DESC LIMIT 1)"""
    ):
        tid = r["thread_id"]
        addr = (r["from_addr"] or "").strip().lower()
        subj = normalise_subject(r["thread_subject"] or "")
        threads_by_id[tid] = (addr, subj)
        if addr:
            threads_by_sender.setdefault(addr, []).append(tid)
            if subj:
                threads_by_pair.setdefault((addr, subj), []).append(tid)

    sent_by_thread: dict[str, float] = {}
    for r in conn.execute("SELECT thread_id, to_addr, subject, sent_at FROM send_ledger"):
        ts = float(r["sent_at"] or 0)
        tid = (r["thread_id"] or "").strip()
        if tid and tid in threads_by_id:
            sent_by_thread[tid] = max(ts, sent_by_thread.get(tid, 0.0))
            continue
        addr = (r["to_addr"] or "").strip().lower()
        subj = normalise_subject(r["subject"] or "")
        matched_tids = threads_by_pair.get((addr, subj), [])
        if not matched_tids and addr:
            # Only fall back to sender-level match when the sender has one thread
            # and no explicit thread_id was recorded.
            sender_tids = threads_by_sender.get(addr, [])
            if len(sender_tids) == 1:
                matched_tids = sender_tids
        for mtid in matched_tids:
            sent_by_thread[mtid] = max(ts, sent_by_thread.get(mtid, 0.0))

    updated = 0
    for tid, ts in sent_by_thread.items():
        cur = conn.execute(
            "UPDATE threads SET last_outbound=? WHERE id=? "
            "AND (last_outbound IS NULL OR last_outbound < ?)",
            (ts, tid, ts),
        )
        updated += cur.rowcount or 0
    conn.commit()
    return updated
