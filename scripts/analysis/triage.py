"""Thread-level triage over a sweep file.

    ./.venv/bin/python scripts/analysis/triage.py [--sweep PATH] [--stalled 4]

Prints: threads awaiting a reply, follow-up debt (stalled > N days), and the
label each thread should carry.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from gmail_handler.threads import follow_up_debt, triage  # noqa: E402


def _default_sweep() -> Path:
    for p in (ROOT / "data" / "inbox_sweep.json",
              ROOT / "data" / "archive" / "inbox_sweep2.json",
              ROOT / "data" / "archive" / "inbox_sweep.json"):
        if p.exists():
            return p
    return ROOT / "data" / "inbox_sweep.json"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sweep", default=str(_default_sweep()))
    ap.add_argument("--stalled", type=float, default=4.0)
    ap.add_argument("--limit", type=int, default=15)
    args = ap.parse_args()

    p = Path(args.sweep)
    if not p.exists():
        print(f"sweep file not found: {p}")
        return 1
    data = json.loads(p.read_text(encoding="utf-8"))
    rows = data.get("rows", data) if isinstance(data, dict) else data

    # addresses we have already replied to, so their threads are not "owed"
    replied: set[str] = set()
    db = ROOT / "data" / "recruitment.db"
    if db.exists():
        import sqlite3
        try:
            with sqlite3.connect(db) as conn:
                replied = {r[0].lower() for r in conn.execute("SELECT to_addr FROM send_ledger")}
        except sqlite3.Error:
            replied = set()

    states = triage(rows, now=datetime.now(), stall_after_days=args.stalled, replied=replied)
    awaiting = [s for s in states if s.awaiting_reply]
    debt = follow_up_debt(states)
    labels = Counter(s.label for s in states)

    print(f"sweep: {p}")
    print(f"messages: {len(rows)}   threads: {len(states)}")
    print(f"awaiting reply: {len(awaiting)}   follow-up debt: {len(debt)}")
    print("labels:", dict(labels))
    stages: dict[str, int] = {}
    for s in states:
        stages[s.stage] = stages.get(s.stage, 0) + 1
    print("stages:", stages)
    if debt:
        print(f"\n--- follow-up debt (quiet > {args.stalled:g} days) ---")
        for s in debt[: args.limit]:
            print(f"  {s.stalled_days:>5.1f}d  {s.counterpart[:38]:<38} {s.category:<24} {s.subject[:46]}")
    if awaiting:
        print(f"\n--- awaiting reply ---")
        for s in awaiting[: args.limit]:
            print(f"  [{s.importance:.2f}] {s.stage:<9} {s.counterpart[:34]:<34} "
                  f"{s.label:<20} {s.subject[:40]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
