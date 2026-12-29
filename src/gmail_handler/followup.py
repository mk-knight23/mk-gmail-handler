"""Follow-up engine.

Tracks conversations that have gone quiet and nudges them — but only twice,
never after a rejection or an offer, and never into a thread where the
recruiter already replied. Nagging costs more than silence.
"""

from __future__ import annotations

import hashlib
import json
import re
import time

from . import compose, reconcile
from .db import audit, kv_get
from .knowledge import KnowledgeBase

INACTIVE_STATUSES = ("open",)

# "Update on your application…", "Clayco Update – …", "Important information
# about your application…" — these carry the rejection text past the snippet
# we store, so the classifier can miss them. Never follow up on one.
_REJECTION_HINT = re.compile(
    r"(update[s]?\s+(?:on\s+)?(?:your\s+|my\s+)?application"
    r"|application\s+(?:status|update)"
    r"|important information about your application"
    r"|update\s+[-–—])",
    re.I,
)


def looks_like_rejection(subject: str, snippet: str = "") -> bool:
    return bool(_REJECTION_HINT.search(subject or ""))


def threads_due(conn, cfg, now: float | None = None) -> list:
    now = now or time.time()
    first_after = float(cfg.get("followup.first_after_hours", 96)) * 3600
    min_gap = float(cfg.get("followup.min_gap_hours", 96)) * 3600
    max_fu = int(cfg.get("followup.max_followups", 2))
    exclude = set(cfg.get("followup.exclude_categories") or [])

    rows = conn.execute("SELECT * FROM threads").fetchall()
    due = []
    for t in rows:
        if t["status"] not in INACTIVE_STATUSES:
            continue
        if (t["followups_sent"] or 0) >= max_fu:
            continue
        last_out = t["last_outbound"] or 0
        # Never follow up on a thread we owe a reply to.
        last_inbound_msg = conn.execute(
            "SELECT MAX(received_at) m FROM messages WHERE thread_id=? AND direction='in'",
            (t["id"],),
        ).fetchone()["m"] or 0
        if last_inbound_msg > last_out:
            continue
        anchor = max(last_out, last_inbound_msg)
        wait = first_after if not t["followups_sent"] else min_gap
        if now - anchor < wait:
            continue
        # Category-based exclusions (rejections, offers, suspicious).
        cats = [r["category"] for r in conn.execute(
            "SELECT category FROM messages WHERE thread_id=? AND category IS NOT NULL",
            (t["id"],),
        ).fetchall()]
        if any(c in exclude for c in cats):
            continue
        latest = conn.execute(
            "SELECT subject FROM messages WHERE thread_id=? ORDER BY received_at DESC LIMIT 1",
            (t["id"],)).fetchone()
        if latest and looks_like_rejection(latest["subject"] or ""):
            continue
        if not t["application_id"]:
            # Only chase threads we can tie to a real application.
            continue
        due.append(t)
    return due


def create_followup_decision(conn, cfg, kb: KnowledgeBase, thread,
                             gmail=None, now: float | None = None) -> dict | None:
    now = now or time.time()
    if cfg.stop_file.exists() or kv_get(conn, "paused", "0") != "0":
        return None
    attempt = (thread["followups_sent"] or 0) + 1

    app = conn.execute(
        "SELECT company, title FROM applications WHERE id=?", (thread["application_id"],)
    ).fetchone()
    last_msg = conn.execute(
        "SELECT from_addr, from_name, subject, rfc_message_id FROM messages "
        "WHERE thread_id=? ORDER BY received_at DESC LIMIT 1", (thread["id"],)
    ).fetchone()
    if not last_msg:
        return None

    draft = compose.build_followup(
        kb=kb,
        seed=thread["id"] + str(attempt),
        recruiter=last_msg["from_name"] or "",
        recruiter_email=last_msg["from_addr"] or "",
        company=app["company"] if app else None,
        role=app["title"] if app else None,
        subject_in=last_msg["subject"] or thread["subject"] or "",
        attempt=attempt,
    )

    mode = conn.execute(
        "SELECT value FROM kv WHERE key='mode_override'"
    ).fetchone()
    mode = (mode["value"] if mode else None) or cfg.get("mode.default", "draft")

    idem = "fu:v1:%s:%d" % (
        thread["id"],
        attempt,
    )
    if conn.execute("SELECT 1 FROM decisions WHERE idempotency_key=?", (idem,)).fetchone():
        return None

    cur = conn.execute(
        """INSERT INTO decisions
           (idempotency_key, message_id, thread_id, category, action, confidence, reasons,
            template, subject, body, status, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (idem, None, thread["id"], "follow_up",
         "send" if mode == "send" else "draft", 1.0,
         json.dumps([f"no reply for >{cfg.get('followup.first_after_hours')}h",
                     f"follow-up attempt {attempt}"]),
         draft.template, draft.subject, draft.body, "pending", now, now),
    )
    decision_id = cur.lastrowid

    sent = False
    status = "draft_ready"
    if mode == "send" and gmail is not None:
        # Reuse the same caps as the main pipeline.
        hour = conn.execute("SELECT COUNT(*) c FROM send_ledger WHERE sent_at > ?",
                            (now - 3600,)).fetchone()["c"]
        day = conn.execute("SELECT COUNT(*) c FROM send_ledger WHERE sent_at > ?",
                           (now - 86400,)).fetchone()["c"]
        if (hour < int(cfg.get("safety.max_sends_per_hour", 12))
                and day < int(cfg.get("safety.max_sends_per_day", 40))):
            outcome = reconcile.guarded_send(
                conn,
                gmail,
                cfg=cfg, account=cfg.account_email,
                decision_id=decision_id,
                thread_id=thread["id"],
                to_addr=last_msg["from_addr"],
                subject=draft.subject,
                body=draft.body,
                in_reply_to=last_msg["rfc_message_id"] or None,
                references=last_msg["rfc_message_id"] or None,
                now=now,
            )
            if outcome["status"] == "sent":
                sent = True
                status = "sent"
                try:
                    conn.execute(
                        "INSERT INTO send_ledger(decision_id, sent_at, to_addr, thread_id,"
                        " gmail_message_id, subject, body_hash) VALUES (?,?,?,?,?,?,?)",
                        (decision_id, now, last_msg["from_addr"], thread["id"],
                         outcome.get("gmail_id", ""), draft.subject,
                         hashlib.sha256(draft.body.encode()).hexdigest()),
                    )
                except Exception as exc:                   # noqa: BLE001
                    conn.execute("UPDATE decisions SET reasons=? WHERE id=?",
                                 (json.dumps([f"ledger write failed: {exc}",
                                              f"intent {outcome['operation_id']}"]),
                                  decision_id))
                conn.execute(
                    "UPDATE threads SET last_outbound=?, followups_sent=? WHERE id=?",
                    (now, attempt, thread["id"]),
                )
            elif outcome["status"] == "send_unknown":
                status = "send_unknown"
                conn.execute("UPDATE decisions SET reasons=? WHERE id=?",
                             (json.dumps(["send outcome unknown; not auto-retried",
                                          str(outcome.get("error", ""))]), decision_id))
            elif outcome["status"] == "reconciliation_required":
                status = "reconciliation_required"
                conn.execute("UPDATE decisions SET reasons=? WHERE id=?",
                             (json.dumps(["outbound intent already recorded; routed to review",
                                          str(outcome.get("state", ""))]), decision_id))
            else:
                status = "no_channel"
        else:
            status = "rate_limited"

    if not sent:
        conn.execute("UPDATE threads SET followups_sent=? WHERE id=?",
                     (attempt, thread["id"]))

    conn.execute("UPDATE decisions SET status=?, updated_at=? WHERE id=?",
                 (status, now, decision_id))
    conn.execute(
        "INSERT INTO followups(thread_id, decision_id, due_at, status, attempt, created_at) "
        "VALUES (?,?,?,?,?,?)",
        (thread["id"], decision_id, now, status, attempt, now),
    )
    audit(conn, "followup", status, thread["id"], {"attempt": attempt})
    return {"thread_id": thread["id"], "decision_id": decision_id,
            "status": status, "attempt": attempt,
            "company": app["company"] if app else None}


def run_followups(conn, cfg, kb: KnowledgeBase, gmail=None) -> list[dict]:
    if not cfg.get("followup.enabled", True):
        return []
    out = []
    for thread in threads_due(conn, cfg):
        try:
            res = create_followup_decision(conn, cfg, kb, thread, gmail=gmail)
            if res:
                out.append(res)
        except Exception as exc:                           # noqa: BLE001
            out.append({"thread_id": thread["id"], "error": str(exc)})
    return out
