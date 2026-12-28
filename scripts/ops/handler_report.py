#!/usr/bin/env python3
"""Read-only status report for the recruitment handler database.

    ./.venv/bin/python scripts/ops/handler_report.py [--db PATH] [--json] [--days 7]

The database is opened with the SQLite URI flag ``mode=ro`` (falling back to
``immutable=1``; a quiescent DB with no ``-wal`` sidecar is opened immutable
first so no sidecar files are created) so this report can be run against the
live production DB while the handler is paused without ever writing, locking or
checkpointing it.

Every section degrades to ``"unknown"`` when a table or column is absent or the
file is missing/corrupt: a report must never raise on an older or half-written
database.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

UNKNOWN = "unknown"
DEFAULT_DB = "data/recruitment.db"
FAILED_LIST_LIMIT = 25
AWAITING_LIMIT = 20

# kv key aliases: the handler writes last_run_at / last_run_error, older
# snapshots used last_run / last_error.
KV_KEYS = {
    "paused": ("paused",),
    "last_run": ("last_run_at", "last_run"),
    "last_error": ("last_run_error", "last_error"),
    "mode_override": ("mode_override",),
}


# --------------------------------------------------------------------- open
def connect_readonly(db_path: str | Path) -> sqlite3.Connection | None:
    """Open the DB read-only. Returns None when the file does not exist."""
    path = Path(db_path)
    if not path.exists():
        return None
    resolved = path.resolve()
    # A quiescent DB (no -wal sidecar) is opened immutable first so SQLite does
    # not even create -wal/-shm files; a live WAL database uses mode=ro.
    wal = path.with_name(path.name + "-wal")
    order = ("mode=ro&immutable=1", "mode=ro") if not wal.exists() else (
        "mode=ro", "mode=ro&immutable=1")
    last_err: Exception | None = None
    for params in order:
        uri = f"file:{quote(str(resolved))}?{params}"
        try:
            conn = sqlite3.connect(uri, uri=True, timeout=5.0)
            conn.row_factory = sqlite3.Row
            # Force a read so a locked/read-only-WAL failure surfaces here.
            conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
            return conn
        except sqlite3.Error as exc:                      # noqa: PERF203
            last_err = exc
            try:
                conn.close()
            except Exception:                             # noqa: BLE001
                pass
    if last_err is not None:
        raise last_err
    return None


# ------------------------------------------------------------------ helpers
def _iso(ts: float | None) -> str | None:
    if ts is None or ts == UNKNOWN:
        return None
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def _tables(conn: sqlite3.Connection) -> set[str] | None:
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view')"
        ).fetchall()
    except sqlite3.Error:
        return None
    return {r[0] for r in rows}


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    try:
        return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    except sqlite3.Error:
        return set()


def _count(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> object:
    try:
        row = conn.execute(sql, params).fetchone()
    except sqlite3.Error:
        return UNKNOWN
    if not row or row[0] is None:
        return 0
    try:
        return int(row[0])
    except (TypeError, ValueError):
        return UNKNOWN


def _kv_map(conn: sqlite3.Connection, tables: set[str] | None) -> dict[str, object]:
    out: dict[str, object] = {k: UNKNOWN for k in KV_KEYS}
    if not tables or "kv" not in tables:
        return out
    for key, aliases in KV_KEYS.items():
        for alias in aliases:
            try:
                row = conn.execute(
                    "SELECT value FROM kv WHERE key=?", (alias,)
                ).fetchone()
            except sqlite3.Error:
                out[key] = UNKNOWN
                break
            if row is not None:
                out[key] = row[0] if row[0] is not None else ""
                break
    return out


def _parse_reasons(raw: object) -> str:
    if raw is None:
        return ""
    if isinstance(raw, (list, tuple)):
        return "; ".join(str(x) for x in raw if x)
    text = str(raw)
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError):
        return text.strip().replace("\n", " ")[:400]
    if isinstance(parsed, list):
        return "; ".join(str(x) for x in parsed if x).replace("\n", " ")[:400]
    if isinstance(parsed, dict):
        return json.dumps(parsed, default=str)[:400]
    return str(parsed)[:400]


# ------------------------------------------------------------------ sections
def _decisions(conn, tables, since: float) -> tuple[dict, list, dict]:
    section: dict[str, object] = {
        "total_all": UNKNOWN, "in_window": UNKNOWN,
        "by_status": {}, "by_category": {},
    }
    top: list[dict] = []
    failed_info: dict[str, object] = {"total": UNKNOWN, "in_window": UNKNOWN}
    if not tables or "decisions" not in tables:
        return section, top, failed_info

    cols = _columns(conn, "decisions")
    has_created = "created_at" in cols
    section["total_all"] = _count(conn, "SELECT COUNT(*) FROM decisions")
    if has_created:
        section["in_window"] = _count(
            conn, "SELECT COUNT(*) FROM decisions WHERE created_at >= ?", (since,))
        where, params = " WHERE created_at >= ?", (since,)
    else:
        where, params = "", ()

    for target, col in (("by_status", "status"), ("by_category", "category")):
        if col not in cols:
            section[target] = {}
            continue
        try:
            rows = conn.execute(
                f"SELECT COALESCE({col}, '(none)') AS k, COUNT(*) AS n "
                f"FROM decisions{where} GROUP BY 1 ORDER BY n DESC, k", params
            ).fetchall()
            section[target] = {str(r["k"]): int(r["n"]) for r in rows}
        except sqlite3.Error:
            section[target] = {}

    by_cat = section.get("by_category") or {}
    if isinstance(by_cat, dict):
        top = [{"category": k, "count": v} for k, v in by_cat.items()][:5]

    # ---- failed decisions (all time, capped; attempts may be a missing column)
    if "status" not in cols:
        return section, top, failed_info
    failed_info["total"] = _count(
        conn, "SELECT COUNT(*) FROM decisions WHERE status='failed'")
    if has_created:
        failed_info["in_window"] = _count(
            conn,
            "SELECT COUNT(*) FROM decisions WHERE status='failed' AND created_at >= ?",
            (since,))

    want = ["idempotency_key", "category", "action", "attempts", "last_attempt_at",
            "created_at", "updated_at", "reasons"]
    select_cols = [c for c in want if c in cols]
    order_col = ("last_attempt_at" if "last_attempt_at" in cols
                 else "updated_at" if "updated_at" in cols
                 else "created_at" if has_created else "id")
    try:
        rows = conn.execute(
            f"SELECT {', '.join(select_cols)} FROM decisions WHERE status='failed' "
            f"ORDER BY COALESCE({order_col}, 0) DESC, id DESC LIMIT ?",
            (FAILED_LIST_LIMIT,),
        ).fetchall()
    except sqlite3.Error:
        return section, top, failed_info

    failed: list[dict] = []
    for r in rows:
        d = dict(r)
        attempts = d.get("attempts", UNKNOWN)
        last_at = d.get("last_attempt_at", UNKNOWN)
        failed.append({
            "idempotency_key": d.get("idempotency_key"),
            "category": d.get("category") or UNKNOWN,
            "action": d.get("action") or UNKNOWN,
            "attempts": attempts if attempts is not None else 0,
            "last_attempt_at": last_at if last_at is not None else None,
            "last_attempt_iso": _iso(last_at),
            "created_at": d.get("created_at"),
            "updated_at": d.get("updated_at"),
            "reason": _parse_reasons(d.get("reasons")),
        })
    failed_info["rows"] = failed
    return section, top, failed_info


def _send_ledger(conn, tables, since: float, now: float) -> dict:
    section = {"total_all": UNKNOWN, "window": UNKNOWN, "last_24h": UNKNOWN}
    if not tables or "send_ledger" not in tables:
        return section
    cols = _columns(conn, "send_ledger")
    section["total_all"] = _count(conn, "SELECT COUNT(*) FROM send_ledger")
    if "sent_at" not in cols:
        return section
    section["window"] = _count(
        conn, "SELECT COUNT(*) FROM send_ledger WHERE sent_at >= ?", (since,))
    section["last_24h"] = _count(
        conn, "SELECT COUNT(*) FROM send_ledger WHERE sent_at >= ?", (now - 86400,))
    return section


def _awaiting_reply(conn, tables, limit: int) -> dict:
    section: dict[str, object] = {"count": UNKNOWN, "limit": limit, "threads": []}
    if not tables or not {"threads", "messages", "send_ledger"} <= tables:
        return section
    try:
        from gmail_handler.ingest import awaiting_reply_threads
        rows = awaiting_reply_threads(conn, limit=limit)
    except Exception:                                     # noqa: BLE001
        return section
    threads = []
    for r in rows:
        d = dict(r)
        threads.append({
            "id": d.get("id"),
            "subject": d.get("subject"),
            "counterpart": d.get("counterpart"),
            "category": d.get("category"),
            "received_at": d.get("received_at"),
            "received_iso": _iso(d.get("received_at")),
            "last_inbound": d.get("last_inbound"),
            "last_outbound": d.get("last_outbound"),
        })
    section["count"] = len(threads)
    section["threads"] = threads
    return section


def _table_sizes(conn, tables) -> dict:
    out: dict[str, object] = {}
    for name in ("messages", "threads", "companies", "recruiters"):
        if not tables or name not in tables:
            out[name] = UNKNOWN
        else:
            out[name] = _count(conn, f"SELECT COUNT(*) FROM {name}")
    return out


# -------------------------------------------------------------------- build
def build_report(db_path: str | Path, *, days: int = 7,
                 now: float | None = None,
                 awaiting_limit: int = AWAITING_LIMIT) -> dict:
    """Collect the full report dict. Never raises on DB/schema problems."""
    now = time.time() if now is None else float(now)
    since = now - max(0, int(days)) * 86400
    report: dict = {
        "generated_at": now,
        "generated_at_iso": _iso(now),
        "db_path": str(db_path),
        "db_state": "ok",
        "window_days": int(days),
        "window": {"since": since, "until": now, "since_iso": _iso(since)},
        "decisions": {"total_all": UNKNOWN, "in_window": UNKNOWN,
                      "by_status": {}, "by_category": {}},
        "top_categories": [],
        "failed": {"total": UNKNOWN, "in_window": UNKNOWN, "rows": []},
        "send_ledger": {"total_all": UNKNOWN, "window": UNKNOWN, "last_24h": UNKNOWN},
        "awaiting_reply": {"count": UNKNOWN, "limit": awaiting_limit, "threads": []},
        "tables": {"messages": UNKNOWN, "threads": UNKNOWN,
                   "companies": UNKNOWN, "recruiters": UNKNOWN},
        "kv": {k: UNKNOWN for k in KV_KEYS},
    }

    if not Path(db_path).exists():
        report["db_state"] = "missing"
        return report

    try:
        conn = connect_readonly(db_path)
    except sqlite3.Error:
        report["db_state"] = "unreadable"
        return report
    if conn is None:
        report["db_state"] = "missing"
        return report

    try:
        tables = _tables(conn)
        if tables is None:
            report["db_state"] = "unreadable"
            return report
        report["kv"] = _kv_map(conn, tables)
        report["tables"] = _table_sizes(conn, tables)
        decisions, top, failed = _decisions(conn, tables, since)
        report["decisions"] = decisions
        report["top_categories"] = top
        report["failed"] = failed
        report["send_ledger"] = _send_ledger(conn, tables, since, now)
        report["awaiting_reply"] = _awaiting_reply(conn, tables, awaiting_limit)
    except sqlite3.Error:
        report["db_state"] = "unreadable"
    finally:
        try:
            conn.close()
        except Exception:                                 # noqa: BLE001
            pass
    return report


# --------------------------------------------------------------------- text
def _fmt(v: object) -> str:
    if v is None:
        return "-"
    if isinstance(v, dict):
        return ", ".join(f"{k}={val}" for k, val in v.items()) or "(none)"
    return str(v)


def render_text(report: dict) -> str:
    lines: list[str] = []
    lines.append("MK Gmail Handler — status report (read-only)")
    lines.append(f"  db            : {report['db_path']} [{report['db_state']}]")
    lines.append(
        f"  generated     : {report.get('generated_at_iso') or _fmt(report['generated_at'])}"
        f" | window: {report['window_days']}d "
        f"(since {report['window'].get('since_iso') or '-'})")

    dec = report["decisions"]
    lines.append("")
    lines.append("Decisions")
    lines.append(f"  total (all time) : {_fmt(dec.get('total_all'))}")
    lines.append(f"  in window        : {_fmt(dec.get('in_window'))}")
    lines.append(f"  by status        : {_fmt(dec.get('by_status'))}")
    lines.append(f"  by category      : {_fmt(dec.get('by_category'))}")
    top = report.get("top_categories") or []
    top_txt = ", ".join(f"{t['category']}={t['count']}" for t in top) or "(none)"
    lines.append(f"  top {len(top)} categories : {top_txt}")

    failed = report["failed"]
    rows = failed.get("rows") or []
    lines.append("")
    lines.append(f"Failed decisions (total={_fmt(failed.get('total'))}, "
                 f"in window={_fmt(failed.get('in_window'))}, showing {len(rows)})")
    for r in rows:
        when = r.get("last_attempt_iso") or _iso(r.get("updated_at")) or "-"
        reason = (r.get("reason") or "").strip() or "(no reason recorded)"
        lines.append(
            f"  - {r.get('idempotency_key')} [{r.get('category')}] "
            f"attempts={_fmt(r.get('attempts'))} last_attempt={when} "
            f"reason={reason}")
    if not rows:
        lines.append("  (none)")

    led = report["send_ledger"]
    lines.append("")
    lines.append("Send ledger")
    lines.append(f"  total={_fmt(led.get('total_all'))} | "
                 f"window({report['window_days']}d)={_fmt(led.get('window'))} | "
                 f"last24h={_fmt(led.get('last_24h'))}")

    aw = report["awaiting_reply"]
    threads = aw.get("threads") or []
    lines.append("")
    lines.append(f"Awaiting reply (count={_fmt(aw.get('count'))}, "
                 f"limit={aw.get('limit')})")
    for t in threads:
        lines.append(
            f"  - {t.get('id')} <{t.get('counterpart')}> [{t.get('category')}] "
            f"{t.get('received_iso') or '-'} :: {(t.get('subject') or '')[:70]}")
    if not threads:
        lines.append("  (none)")

    sizes = report["tables"]
    lines.append("")
    lines.append("Table sizes")
    lines.append("  " + " | ".join(f"{k}={_fmt(v)}" for k, v in sizes.items()))

    kv = report["kv"]
    lines.append("")
    lines.append("KV state")
    lines.append(f"  paused={_fmt(kv.get('paused'))} | "
                 f"mode_override={_fmt(kv.get('mode_override'))}")
    lines.append(f"  last_run={_fmt(kv.get('last_run'))} "
                 f"({_iso(kv.get('last_run')) or '-'}) | "
                 f"last_error={_fmt(kv.get('last_error')) or '(empty)'}")
    return "\n".join(lines)


# ---------------------------------------------------------------------- cli
def _resolve_db(value: str) -> Path:
    p = Path(value).expanduser()
    if p.is_absolute() or p.exists():
        return p
    candidate = ROOT / p
    return candidate if candidate.exists() else p


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Read-only status report for the handler database.")
    ap.add_argument("--db", default=DEFAULT_DB,
                    help=f"database path (default: {DEFAULT_DB})")
    ap.add_argument("--json", action="store_true", help="emit JSON instead of text")
    ap.add_argument("--days", type=int, default=7, help="window in days (default 7)")
    args = ap.parse_args(argv)

    db_path = _resolve_db(args.db)
    report = build_report(db_path, days=args.days)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True, default=str))
    else:
        print(render_text(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
