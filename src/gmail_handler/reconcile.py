"""Durable outbound intent tracking and read-only sent reconciliation.

The Handler owns the only authorized mailbox path. This module adds the
safety layer between an approved decision and Gmail delivery:

* every send records a durable intent row *before* the provider call;
* a crash or timeout after the call leaves the intent in ``SEND_UNKNOWN``
  (never auto-retried) until evidence is reconciled;
* ``reconcile`` builds a read-only report from the local send ledger,
  recorded intents and an explicitly supplied Sent-folder snapshot.

States: PREPARED, APPROVED, SEND_STARTED, SENT_CONFIRMED, SEND_UNKNOWN,
FAILED, RECONCILIATION_REQUIRED, CANCELLED.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from typing import Any

from .db import kv_get, transaction

STATES = (
    "PREPARED",
    "APPROVED",
    "SEND_STARTED",
    "SENT_CONFIRMED",
    "SEND_UNKNOWN",
    "FAILED",
    "RECONCILIATION_REQUIRED",
    "CANCELLED",
)

# Any recorded intent in one of these states means an earlier attempt may have
# reached Gmail. Never send again automatically — route to review instead.
BLOCKING_STATES = (
    "PREPARED",
    "APPROVED",
    "SEND_STARTED",
    "SENT_CONFIRMED",
    "SEND_UNKNOWN",
    "RECONCILIATION_REQUIRED",
)

# Only an explicit operator-side failure/cancel clears the operation id for a
# fresh attempt.
RETRYABLE_STATES = ("FAILED", "CANCELLED")


# ------------------------------------------------------------------ identity
def operation_id(account: str, decision_id: int, thread_id: str) -> str:
    """Stable id for one outbound operation, isolated by account and thread."""
    raw = "|".join(
        [
            str(account or "").strip().lower(),
            str(int(decision_id)),
            str(thread_id or "").strip(),
        ]
    )
    return "op-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def body_hash(body: str) -> str:
    return hashlib.sha256((body or "").encode("utf-8")).hexdigest()


# ------------------------------------------------------------- intent store
def get_intent(conn, op_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM send_intents WHERE operation_id = ?", (op_id,)
    ).fetchone()
    return dict(row) if row else None


def blocking_intent(conn, op_id: str) -> dict[str, Any] | None:
    intent = get_intent(conn, op_id)
    if intent and intent.get("state") in BLOCKING_STATES:
        return intent
    return None


def begin_intent(
    conn,
    *,
    operation_id: str,
    decision_id: int,
    account: str,
    thread_id: str,
    to_addr: str,
    subject: str,
    body_hash: str,
    now: float | None = None,
    state: str = "SEND_STARTED",
) -> dict[str, Any]:
    """Persist the outbound intent, or return the existing one untouched.

    An existing blocking intent is never overwritten: the caller sees its
    state and must route the operation to review instead of resending.
    Only FAILED/CANCELLED intents can be re-armed for a fresh attempt.
    """
    now = time.time() if now is None else now
    existing = get_intent(conn, operation_id)
    if existing is None:
        conn.execute(
            """INSERT INTO send_intents
               (operation_id, decision_id, account, thread_id, to_addr, subject,
                body_hash, state, gmail_message_id, error, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                operation_id,
                decision_id,
                account,
                thread_id,
                to_addr,
                subject,
                body_hash,
                state,
                "",
                "",
                now,
                now,
            ),
        )
        return get_intent(conn, operation_id)
    if existing.get("state") in RETRYABLE_STATES:
        conn.execute(
            "UPDATE send_intents SET state=?, error=?, updated_at=? WHERE operation_id=?",
            (state, "", now, operation_id),
        )
        return get_intent(conn, operation_id)
    return existing


def complete_intent(conn, op_id: str, gmail_message_id: str, *, now: float | None = None) -> None:
    now = time.time() if now is None else now
    conn.execute(
        "UPDATE send_intents SET state='SENT_CONFIRMED', gmail_message_id=?,"
        " error='', updated_at=? WHERE operation_id=?",
        (str(gmail_message_id or ""), now, op_id),
    )


def mark_intent_unknown(conn, op_id: str, error: str, *, now: float | None = None) -> None:
    now = time.time() if now is None else now
    conn.execute(
        "UPDATE send_intents SET state='SEND_UNKNOWN', error=?, updated_at=?"
        " WHERE operation_id=?",
        (str(error or "")[:500], now, op_id),
    )


def mark_intent_failed(conn, op_id: str, error: str, *, now: float | None = None) -> None:
    now = time.time() if now is None else now
    conn.execute(
        "UPDATE send_intents SET state='FAILED', error=?, updated_at=?"
        " WHERE operation_id=?",
        (str(error or "")[:500], now, op_id),
    )


def mark_reconciliation_required(
    conn, op_id: str, error: str | None = None, *, now: float | None = None
) -> None:
    now = time.time() if now is None else now
    conn.execute(
        "UPDATE send_intents SET state='RECONCILIATION_REQUIRED',"
        " error=COALESCE(NULLIF(?, ''), error), updated_at=?"
        " WHERE operation_id=? AND state IN ('SEND_STARTED','SEND_UNKNOWN')",
        (str(error or "")[:500], now, op_id),
    )


def prior_attempt(conn, account, thread_id, to_addr, decision_id=None):
    """Block ambiguous recipients across transports, including regenerated decisions."""
    return conn.execute(
        """SELECT operation_id FROM send_intents
           WHERE state NOT IN ('FAILED','CANCELLED')
           AND (decision_id=? OR (lower(account)=lower(?) AND state!='SENT_CONFIRMED'
                AND (thread_id=? OR lower(trim(to_addr))=lower(trim(?))))) LIMIT 1""",
        (decision_id, account, thread_id, to_addr),
    ).fetchone()


def send_enabled(conn, cfg) -> bool:
    return (
        not cfg.stop_file.exists()
        and kv_get(conn, "paused", "0") == "0"
        and (kv_get(conn, "mode_override") or cfg.get("mode.default")) == "send"
    )


def guarded_send(
    conn,
    gmail,
    *,
    cfg=None,
    account: str,
    decision_id: int,
    thread_id: str,
    to_addr: str,
    subject: str,
    body: str,
    in_reply_to: str | None = None,
    references: str | None = None,
    attachments: list[str] | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    """Send once through a durable intent; never blind-retry an ambiguous send.

    Returns a dict with ``status`` one of ``sent``, ``send_unknown``,
    ``reconciliation_required`` or ``no_channel``.
    """
    now = time.time() if now is None else now
    op_id = operation_id(account, decision_id, thread_id)
    # Serialize the read and claim. Commit before any network activity.
    with transaction(conn):
        if conn.execute("SELECT 1 FROM send_ledger WHERE decision_id=?", (decision_id,)).fetchone():
            return {"status": "reconciliation_required", "operation_id": op_id,
                    "state": "SENT_CONFIRMED", "gmail_id": "",
                    "error": "decision already recorded in send ledger"}
        existing = get_intent(conn, op_id)
        if existing and existing.get("state") in BLOCKING_STATES:
            state = str(existing.get("state") or "")
            if state in ("SEND_STARTED", "SEND_UNKNOWN"):
                mark_reconciliation_required(conn, op_id, None, now=now)
            return {
                "status": "reconciliation_required",
                "operation_id": op_id,
                "state": state,
                "gmail_id": str(existing.get("gmail_message_id") or ""),
                "error": "outbound intent already recorded; review instead of resending",
            }
        prior = prior_attempt(conn, account, thread_id, to_addr, decision_id)
        if prior:
            return {"status": "reconciliation_required", "operation_id": prior[0],
                    "state": "RECONCILIATION_REQUIRED", "gmail_id": "",
                    "error": "prior attempt requires review"}
        intent = begin_intent(
            conn,
            operation_id=op_id,
            decision_id=decision_id,
            account=account,
            thread_id=thread_id,
            to_addr=to_addr,
            subject=subject,
            body_hash=body_hash(body),
            now=now,
        )
        if str(intent.get("state") or "") != "SEND_STARTED":
            return {
                "status": "reconciliation_required",
                "operation_id": op_id,
                "state": str(intent.get("state") or ""),
                "gmail_id": str(intent.get("gmail_message_id") or ""),
                "error": "outbound intent already recorded; review instead of resending",
            }
    if (cfg is None or not account or account.lower() != cfg.account_email.lower()
            or not send_enabled(conn, cfg)):
        mark_intent_failed(conn, op_id, "send disabled", now=now)
        return {"status": "no_channel", "operation_id": op_id,
                "state": "FAILED", "gmail_id": "", "error": "send disabled"}
    if gmail is None:
        mark_intent_failed(conn, op_id, "no Gmail channel available", now=now)
        return {
            "status": "no_channel",
            "operation_id": op_id,
            "state": "FAILED",
            "gmail_id": "",
            "error": "no Gmail channel available",
        }
    try:
        resp = gmail.send(
            to_addr=to_addr,
            subject=subject,
            body=body,
            thread_id=thread_id,
            in_reply_to=in_reply_to,
            references=references,
            attachments=attachments,
        )
    except PermissionError as exc:
        # The channel refused before any provider call (guard disabled): nothing
        # was sent, so this is a deterministic, retryable failure.
        mark_intent_failed(conn, op_id, str(exc), now=now)
        return {
            "status": "no_channel",
            "operation_id": op_id,
            "state": "FAILED",
            "gmail_id": "",
            "error": str(exc),
        }
    except Exception as exc:                                        # noqa: BLE001
        # The provider may have accepted the message before failing. The
        # intent stays ambiguous and is never retried automatically.
        mark_intent_unknown(conn, op_id, str(exc), now=now)
        return {
            "status": "send_unknown",
            "operation_id": op_id,
            "state": "SEND_UNKNOWN",
            "gmail_id": "",
            "error": str(exc),
        }
    gmail_id = resp.get("id") if isinstance(resp, dict) else None
    if not isinstance(gmail_id, str) or not gmail_id.strip():
        error = "provider returned no stable message ID"
        mark_intent_unknown(conn, op_id, error, now=now)
        return {"status": "send_unknown", "operation_id": op_id,
                "state": "SEND_UNKNOWN", "gmail_id": "", "error": error}
    gmail_id = gmail_id.strip()
    complete_intent(conn, op_id, gmail_id, now=now)
    return {
        "status": "sent",
        "operation_id": op_id,
        "state": "SENT_CONFIRMED",
        "gmail_id": gmail_id,
        "error": "",
    }


# ------------------------------------------------------------- reconciliation
def _field(row: dict, *names: str):
    for name in names:
        if name in row and row[name] is not None:
            return row[name]
    return ""


def _index_side(rows, expected_account: str | None) -> dict[str, Any]:
    by_id: dict[str, list[dict]] = {}
    ambiguous: list[dict] = []
    mismatch: list[dict] = []
    total = 0
    for raw in rows or []:
        row = dict(raw)
        total += 1
        acct = str(_field(row, "account", "account_email") or "").strip().lower()
        if expected_account and acct and acct != expected_account:
            mismatch.append(row)
            continue
        mid = str(_field(row, "gmail_message_id", "message_id", "id") or "").strip()
        if not mid:
            # Never join by subject or recipient alone.
            ambiguous.append(row)
            continue
        row["_mid"] = mid
        by_id.setdefault(mid, []).append(row)
    duplicates = [
        {"gmail_message_id": mid, "occurrences": len(items)}
        for mid, items in sorted(by_id.items())
        if len(items) > 1
    ]
    return {
        "by_id": by_id,
        "ambiguous": ambiguous,
        "mismatch": mismatch,
        "duplicates": duplicates,
        "total": total,
    }


def _items(index: dict[str, Any], ids: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for mid in ids:
        rows = index["by_id"][mid]
        item = {"gmail_message_id": mid, "occurrences": len(rows)}
        first = {k: v for k, v in rows[0].items() if k != "_mid"}
        item.update(first)
        out.append(item)
    return out


def _intent_summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        k: row.get(k)
        for k in (
            "operation_id",
            "decision_id",
            "thread_id",
            "to_addr",
            "state",
            "gmail_message_id",
            "error",
            "created_at",
            "updated_at",
        )
    }


def reconcile(
    local_rows,
    sent_rows,
    *,
    account: str | None = None,
    intents=None,
    now: float | None = None,
) -> dict[str, Any]:
    """Read-only reconciliation of local ledger rows against Sent observations."""
    expected = str(account or "").strip().lower() or None
    local = _index_side(local_rows, expected)
    sent = _index_side(sent_rows, expected)
    local_ids = set(local["by_id"])
    sent_ids = set(sent["by_id"])
    matched_ids = sorted(local_ids & sent_ids)
    local_only_ids = sorted(local_ids - sent_ids)
    sent_only_ids = sorted(sent_ids - local_ids)

    intent_rows = [dict(i) for i in (intents or [])]
    states: dict[str, int] = {}
    for row in intent_rows:
        state = str(row.get("state") or "UNKNOWN")
        states[state] = states.get(state, 0) + 1
    pending = [
        row
        for row in intent_rows
        if row.get("state") in ("SEND_STARTED", "SEND_UNKNOWN", "RECONCILIATION_REQUIRED")
    ]
    confirmed_missing = [
        row
        for row in intent_rows
        if row.get("state") == "SENT_CONFIRMED"
        and str(row.get("gmail_message_id") or "").strip() not in local_ids
    ]

    counts = {
        "local_total": local["total"],
        "sent_total": sent["total"],
        "matched": len(matched_ids),
        "local_only": len(local_only_ids),
        "sent_only": len(sent_only_ids),
        "duplicate_local": len(local["duplicates"]),
        "duplicate_sent": len(sent["duplicates"]),
        "ambiguous_local": len(local["ambiguous"]),
        "ambiguous_sent": len(sent["ambiguous"]),
        "account_mismatch_local": len(local["mismatch"]),
        "account_mismatch_sent": len(sent["mismatch"]),
        "pending_intents": len(pending),
        "confirmed_intents_missing_from_ledger": len(confirmed_missing),
    }

    return {
        "schema": "reconcile.v1",
        "generated_at": (time.time() if now is None else now),
        "account": expected or "",
        "counts": counts,
        "matched": _items(local, matched_ids),
        "local_only": _items(local, local_only_ids),
        "sent_only": _items(sent, sent_only_ids),
        "duplicate_local": local["duplicates"],
        "duplicate_sent": sent["duplicates"],
        "ambiguous_local": local["ambiguous"],
        "ambiguous_sent": sent["ambiguous"],
        "account_mismatch_local": local["mismatch"],
        "account_mismatch_sent": sent["mismatch"],
        "intent_states": states,
        "pending_reconciliation": [_intent_summary(r) for r in pending],
        "confirmed_intents_missing_from_ledger": [
            _intent_summary(r) for r in confirmed_missing
        ],
        "note": (
            "matched rows are the only confirmed overlap; sent_only observations are "
            "unexplained evidence to review, not proof of duplicate or missing delivery; "
            "rows without a stable Gmail message id are ambiguous and are never matched "
            "by subject"
        ),
    }


def report_from_db(
    conn,
    *,
    account: str | None = None,
    sent_rows=None,
    now: float | None = None,
) -> dict[str, Any]:
    """Build the reconciliation report from local tables plus supplied Sent rows."""
    ledger = [
        dict(r)
        for r in conn.execute(
            "SELECT l.id, l.decision_id, l.sent_at, l.to_addr, l.thread_id,"
            " l.gmail_message_id, l.subject, l.body_hash, d.status AS decision_status"
            " FROM send_ledger l LEFT JOIN decisions d ON d.id = l.decision_id"
            " ORDER BY l.id"
        ).fetchall()
    ]
    for row in ledger:
        row["account"] = account or ""
    intents = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM send_intents ORDER BY created_at, operation_id"
        ).fetchall()
    ]
    report = reconcile(ledger, sent_rows or [], account=account, intents=intents, now=now)
    try:
        report["intent_history_rows"] = conn.execute(
            "SELECT COUNT(*) c FROM send_intent_history").fetchone()["c"]
    except Exception:  # noqa: BLE001 - history table absent on a pre-upgrade schema
        report["intent_history_rows"] = None
    return report


_GMAIL_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")


def confirm_sent(
    conn,
    operation_id: str,
    gmail_message_id: str,
    *,
    actor: str = "operator",
    now: float | None = None,
) -> dict[str, Any]:
    """Operator-confirmed resolution of an ambiguous send. Never sends anything.

    Records a provider message id the operator read from Gmail's Sent folder:
    moves the intent to SENT_CONFIRMED, marks the decision sent, and writes the
    send_ledger row that was missing (the cooldown/dedupe source of truth).
    Refuses intents that are not ambiguous and ids that are not message-id shaped.
    """
    now = time.time() if now is None else now
    gid = str(gmail_message_id or "").strip()
    if not _GMAIL_ID_RE.match(gid):
        return {"ok": False,
                "error": "gmail_message_id must be a message id (6-64 chars, [A-Za-z0-9_-])"}
    intent = get_intent(conn, operation_id)
    if intent is None:
        return {"ok": False, "error": f"unknown operation_id: {operation_id}"}
    state = str(intent.get("state") or "")
    if state not in ("SEND_UNKNOWN", "RECONCILIATION_REQUIRED", "SEND_STARTED"):
        return {"ok": False, "state": state,
                "error": f"intent is {state}; only ambiguous intents can be confirmed"}
    decision_id = intent.get("decision_id")
    ledger_written = False
    with transaction(conn):
        complete_intent(conn, operation_id, gid, now=now)
        if decision_id is not None:
            conn.execute("UPDATE decisions SET status='sent', updated_at=? WHERE id=?",
                         (now, decision_id))
            exists = conn.execute("SELECT 1 FROM send_ledger WHERE decision_id=?",
                                  (decision_id,)).fetchone()
            if not exists:
                conn.execute(
                    """INSERT INTO send_ledger
                       (decision_id, sent_at, to_addr, thread_id, gmail_message_id,
                        subject, body_hash)
                       VALUES (?,?,?,?,?,?,?)""",
                    (decision_id, now, intent.get("to_addr") or "", intent.get("thread_id") or "",
                     gid, intent.get("subject") or "", intent.get("body_hash") or ""),
                )
                ledger_written = True
        conn.execute(
            "INSERT INTO audit_log(ts,actor,action,target,detail) VALUES(?,?,?,?,?)",
            (now, actor, "intent_confirmed_sent", operation_id,
             json.dumps({"gmail_message_id": gid, "ledger_written": ledger_written})),
        )
    return {"ok": True, "operation_id": operation_id, "state": "SENT_CONFIRMED",
            "gmail_id": gid, "ledger_written": ledger_written, "decision_id": decision_id}


def normalize_sent_observations(raw) -> list[dict[str, Any]]:
    """Accept a Sent-folder snapshot in the forgiving shapes operators export."""
    if isinstance(raw, dict):
        for key in ("messages", "sent", "observations", "items"):
            if isinstance(raw.get(key), list):
                raw = raw[key]
                break
        else:
            raw = [raw]
    if not isinstance(raw, list):
        raise ValueError(
            "Sent observations must be a JSON list or an object with a list field"
        )
    out: list[dict[str, Any]] = []
    for item in raw:
        if isinstance(item, str):
            out.append({"gmail_message_id": item})
        elif isinstance(item, dict):
            out.append(dict(item))
        else:
            raise ValueError("Unsupported sent observation entry")
    return out
