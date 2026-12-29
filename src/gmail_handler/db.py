"""SQLite persistence layer: schema, migrations, and small helpers.

Design notes
------------
* Every table is created with IF NOT EXISTS and the schema is versioned in
  ``kv`` so migrations can be added later without a migration framework.
* ``messages.id`` and ``decisions.idempotency_key`` carry UNIQUE constraints.
  These are the backbone of duplicate-send prevention: a retried or
  re-delivered Gmail message can never produce a second outbound decision.
"""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

SCHEMA_VERSION = 1

DDL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS kv (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS companies (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT NOT NULL,
    name_norm TEXT UNIQUE NOT NULL,
    domain    TEXT,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS applications (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    row_hash       TEXT UNIQUE NOT NULL,
    applied_at     TEXT,
    platform       TEXT,
    job_id         TEXT,
    title          TEXT,
    company        TEXT,
    company_norm   TEXT,
    url            TEXT,
    status         TEXT,
    reason         TEXT,
    application_id TEXT,
    imported_at    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_app_company ON applications(company_norm);
CREATE INDEX IF NOT EXISTS idx_app_status  ON applications(status);

CREATE TABLE IF NOT EXISTS recruiters (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    email      TEXT UNIQUE NOT NULL,
    name       TEXT,
    domain     TEXT,
    company_id INTEGER REFERENCES companies(id),
    first_seen REAL,
    last_seen  REAL,
    trust      TEXT DEFAULT 'unverified'
);

CREATE TABLE IF NOT EXISTS threads (
    id             TEXT PRIMARY KEY,
    subject        TEXT,
    company_id     INTEGER REFERENCES companies(id),
    application_id INTEGER REFERENCES applications(id),
    first_seen     REAL NOT NULL,
    last_inbound   REAL,
    last_outbound  REAL,
    followups_sent INTEGER DEFAULT 0,
    status         TEXT DEFAULT 'open',
    closed_reason  TEXT,
    match_confidence REAL,
    match_signals  TEXT
);

CREATE TABLE IF NOT EXISTS messages (
    id            TEXT PRIMARY KEY,
    thread_id     TEXT,
    rfc_message_id TEXT,
    direction     TEXT,
    from_addr     TEXT,
    from_name     TEXT,
    to_addr       TEXT,
    subject       TEXT,
    received_at   REAL,
    snippet       TEXT,
    body_text     TEXT,
    has_attachment INTEGER DEFAULT 0,
    label_ids     TEXT,
    category      TEXT,
    confidence    REAL,
    rationale     TEXT,
    injection_flag INTEGER DEFAULT 0,
    processed_at  REAL
);
CREATE INDEX IF NOT EXISTS idx_msg_thread ON messages(thread_id);
CREATE INDEX IF NOT EXISTS idx_msg_recv   ON messages(received_at);

CREATE TABLE IF NOT EXISTS decisions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    idempotency_key TEXT UNIQUE NOT NULL,
    message_id      TEXT,
    thread_id       TEXT,
    category        TEXT,
    action          TEXT,
    confidence      REAL,
    reasons         TEXT,
    template        TEXT,
    subject         TEXT,
    body            TEXT,
    status          TEXT,
    created_at      REAL NOT NULL,
    updated_at      REAL,
    attempts        INTEGER DEFAULT 0,
    last_attempt_at REAL
);
CREATE INDEX IF NOT EXISTS idx_dec_status ON decisions(status);

CREATE TABLE IF NOT EXISTS send_ledger (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id     INTEGER UNIQUE REFERENCES decisions(id),
    sent_at         REAL NOT NULL,
    to_addr         TEXT,
    thread_id       TEXT,
    gmail_message_id TEXT,
    subject         TEXT,
    body_hash       TEXT
);

-- Durable outbound intents: written BEFORE gmail.send() so a crash after the
-- provider accepted the request leaves SEND_UNKNOWN (never auto-retried).
CREATE TABLE IF NOT EXISTS send_intents (
    operation_id    TEXT PRIMARY KEY,
    decision_id     INTEGER,
    account         TEXT,
    thread_id       TEXT,
    to_addr         TEXT,
    subject         TEXT,
    body_hash       TEXT,
    state           TEXT NOT NULL,
    gmail_message_id TEXT,
    error           TEXT,
    created_at      REAL NOT NULL,
    updated_at      REAL
);
CREATE INDEX IF NOT EXISTS idx_intent_state ON send_intents(state);
CREATE INDEX IF NOT EXISTS idx_intent_decision ON send_intents(decision_id);

CREATE TABLE IF NOT EXISTS send_intent_history (
    id INTEGER PRIMARY KEY,
    operation_id TEXT NOT NULL,
    state TEXT NOT NULL,
    gmail_message_id TEXT,
    error TEXT,
    recorded_at REAL NOT NULL
);
CREATE TRIGGER IF NOT EXISTS intent_created AFTER INSERT ON send_intents
BEGIN
    INSERT INTO send_intent_history(operation_id,state,gmail_message_id,error,recorded_at)
    VALUES(NEW.operation_id,NEW.state,NEW.gmail_message_id,NEW.error,NEW.created_at);
END;
CREATE TRIGGER IF NOT EXISTS intent_changed AFTER UPDATE ON send_intents
WHEN NEW.state <> OLD.state OR NEW.gmail_message_id IS NOT OLD.gmail_message_id
     OR NEW.error IS NOT OLD.error
BEGIN
    INSERT INTO send_intent_history(operation_id,state,gmail_message_id,error,recorded_at)
    VALUES(NEW.operation_id,NEW.state,NEW.gmail_message_id,NEW.error,
           COALESCE(NEW.updated_at,NEW.created_at));
END;
CREATE TRIGGER IF NOT EXISTS intent_history_no_update BEFORE UPDATE ON send_intent_history
BEGIN
    SELECT RAISE(ABORT, 'send_intent_history is append-only');
END;
CREATE TRIGGER IF NOT EXISTS intent_history_no_delete BEFORE DELETE ON send_intent_history
BEGIN
    SELECT RAISE(ABORT, 'send_intent_history is append-only');
END;

CREATE TABLE IF NOT EXISTS approvals (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id INTEGER UNIQUE REFERENCES decisions(id),
    reason      TEXT,
    created_at  REAL NOT NULL,
    resolved_at REAL,
    resolution  TEXT,
    resolved_by TEXT
);

CREATE TABLE IF NOT EXISTS followups (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id  TEXT,
    decision_id INTEGER,
    due_at     REAL,
    status     TEXT DEFAULT 'due',
    attempt    INTEGER DEFAULT 1,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS calendar_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id   TEXT UNIQUE,
    thread_id  TEXT,
    company    TEXT,
    position   TEXT,
    stage      TEXT,
    start_iso  TEXT,
    end_iso    TEXT,
    tz         TEXT,
    meeting_url TEXT,
    recruiter  TEXT,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS assessments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id   TEXT,
    message_id  TEXT,
    deadline_iso TEXT,
    details     TEXT,
    notified    INTEGER DEFAULT 0,
    created_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS offers (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id    TEXT,
    message_id   TEXT,
    company      TEXT,
    comp_summary TEXT,
    deadline_iso TEXT,
    notified     INTEGER DEFAULT 0,
    created_at   REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    ts     REAL NOT NULL,
    actor  TEXT,
    action TEXT,
    target TEXT,
    detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts);

CREATE TABLE IF NOT EXISTS blocks (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT,
    value      TEXT,
    reason     TEXT,
    created_at REAL NOT NULL,
    UNIQUE(kind, value)
);
"""


def connect(db_path: str | Path) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except Exception:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def _ensure_column(conn: sqlite3.Connection, table: str, column: str,
                   decl: str) -> None:
    """Idempotent ALTER TABLE ADD COLUMN for databases created before a column."""
    cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def init_db(db_path: str | Path) -> sqlite3.Connection:
    conn = connect(db_path)
    conn.executescript(DDL)
    _ensure_column(conn, "decisions", "attempts", "INTEGER DEFAULT 0")
    _ensure_column(conn, "decisions", "last_attempt_at", "REAL")
    cur = conn.execute("SELECT value FROM kv WHERE key='schema_version'")
    row = cur.fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO kv(key,value) VALUES('schema_version',?)", (str(SCHEMA_VERSION),)
        )
    return conn


# ---------------------------------------------------------------- kv helpers
def kv_get(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def kv_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO kv(key,value) VALUES(?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )


def kv_get_json(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    raw = kv_get(conn, key)
    if raw is None:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


def audit(
    conn: sqlite3.Connection,
    actor: str,
    action: str,
    target: str = "",
    detail: dict | None = None,
) -> None:
    conn.execute(
        "INSERT INTO audit_log(ts,actor,action,target,detail) VALUES(?,?,?,?,?)",
        (time.time(), actor, action, target, json.dumps(detail or {}, default=str)),
    )
