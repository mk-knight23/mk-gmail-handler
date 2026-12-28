#!/usr/bin/env python3
"""Backfill companies, recruiters and threads.company_id from stored inbound mail.

Read-only by default: prints what *would* be populated. Pass ``--apply`` to
write. Safe to re-run — all helpers are upserts / COALESCE updates.

    ./.venv/bin/python scripts/ops/backfill_contacts.py [--db PATH] [--dry-run | --apply]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from gmail_handler.db import connect                      # noqa: E402
from gmail_handler.ingest import _record_contact          # noqa: E402
from gmail_handler.matching import match_message          # noqa: E402

DEFAULT_DB = ROOT / "data" / "recruitment.db"


def backfill(conn, *, apply: bool = False) -> dict:
    """Populate companies/recruiters/threads.company_id from inbound messages.

    When ``apply`` is False nothing is written; the returned counts are the
    distinct entities that would be created/updated.
    """
    rows = conn.execute(
        """SELECT id, thread_id, from_addr, from_name, subject, snippet
             FROM messages
            WHERE direction = 'in'
            ORDER BY received_at"""
    ).fetchall()

    stats = {"messages": len(rows), "matched": 0, "companies": 0,
             "recruiters": 0, "threads_linked": 0, "applied": bool(apply)}
    companies: set[str] = set()
    recruiters: set[str] = set()
    threads: set[str] = set()

    for msg in rows:
        try:
            m = match_message(
                conn,
                subject=msg["subject"] or "",
                body=msg["snippet"] or "",
                from_addr=msg["from_addr"] or "",
                from_name=msg["from_name"] or "",
            )
        except Exception:                                  # noqa: BLE001
            continue
        if not m.matched:
            continue
        stats["matched"] += 1
        from_addr = (msg["from_addr"] or "").strip().lower()
        company_name = (m.company or "").strip()
        if company_name:
            companies.add(company_name.lower())
        if from_addr:
            recruiters.add(from_addr)
        if msg["thread_id"]:
            threads.add(msg["thread_id"])

        if not apply:
            continue

        try:
            company_id = _record_contact(
                conn, msg["from_addr"] or "", msg["from_name"] or "", m.company)
        except Exception:                                  # noqa: BLE001
            company_id = None
        if from_addr and company_id is not None:
            conn.execute(
                "UPDATE recruiters SET company_id = COALESCE(company_id, ?)"
                " WHERE email = ?", (company_id, from_addr))
        if msg["thread_id"] and company_id is not None:
            conn.execute(
                "UPDATE threads SET company_id = COALESCE(company_id, ?)"
                " WHERE id = ?", (company_id, msg["thread_id"]))

    if apply:
        conn.commit()

    stats["companies"] = len(companies)
    stats["recruiters"] = len(recruiters)
    stats["threads_linked"] = len(threads)
    return stats


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(DEFAULT_DB), help="sqlite database path")
    ap.add_argument("--apply", action="store_true", help="write changes (default: dry run)")
    ap.add_argument("--dry-run", action="store_true",
                    help="report counts only (default, kept for explicitness)")
    args = ap.parse_args()

    db_path = Path(args.db)
    if not db_path.exists():
        print(json.dumps({"ok": False, "error": f"database not found: {db_path}"}))
        return 1
    apply = bool(args.apply) and not bool(args.dry_run)
    conn = connect(db_path)
    try:
        stats = backfill(conn, apply=apply)
    finally:
        conn.close()
    print(json.dumps({"ok": True, "db": str(db_path), "dry_run": not apply,
                      "stats": stats}, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
