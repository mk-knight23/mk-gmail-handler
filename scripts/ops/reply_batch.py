#!/usr/bin/env python3
"""Preview a curated batch of replies offline.

Usage:
    ./.venv/bin/python scripts/reply_batch.py [--dry] [--file data/reply_batch.json]

Guards, in order:
  * STOP file / paused
  * 24h per-recipient cooldown + identical-thread check (send_ledger)
  * explicit skip list
Live dispatch requires an approved inbound decision in the guarded inbox workflow.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from gmail_handler.config import load_config                      # noqa: E402
from gmail_handler.db import init_db, kv_get                # noqa: E402
from gmail_handler.knowledge import KnowledgeBase                  # noqa: E402
from gmail_handler.outreach import build_outreach                  # noqa: E402

import importlib.util                                        # noqa: E402
spec = importlib.util.spec_from_file_location(
    "hourly_scan", ROOT / "scripts" / "ops" / "hourly_scan.py")
hourly = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hourly)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--file", default=str(ROOT / "data" / "reply_batch.json"))
    args = ap.parse_args()

    cfg = load_config(reload=True)
    conn = init_db(cfg.db_path)
    kb = KnowledgeBase(cfg.profile_json_path, cfg.answers_json_path,
                       cfg.resume_verified_path)

    if cfg.stop_file.exists():
        print("HALTED: STOP file present")
        return 0
    if kv_get(conn, "paused", "0") == "1":
        print("HALTED: paused")
        return 0

    batch = json.loads(Path(args.file).read_text())
    plan = []
    for item in batch:
        em = item["email"]
        if item.get("force"):
            # Curated exception: a genuinely NEW thread with the same person.
            # Still refuse an identical subject to that recipient.
            ns = hourly._norm_subj(item["subject"])
            rows = conn.execute("SELECT to_addr, subject FROM send_ledger").fetchall()
            guard = ""
            for r in rows:
                if ((r["to_addr"] or "").lower().strip() == em.lower()
                        and hourly._norm_subj(r["subject"]) == ns):
                    guard = "already replied to this exact thread"
                    break
        else:
            guard = hourly.already_replied(conn, em, item["subject"])
        if guard:
            print(f"SKIP  {em:<38} {guard}")
            continue
        reply = build_outreach(
            kb, seed=item["subject"][:40], recruiter=item.get("recruiter", ""),
            recruiter_email=em,
            company=item.get("company"), role=item.get("role"),
            subject_in=item["subject"], kind=item.get("kind", "outreach"),
            category=item.get("category"),
            context_line=item.get("context", ""),
        )
        plan.append({**item, "body": reply.body, "reply_subject": reply.subject,
                     "lines": reply.lines})

    print(f"\nPLANNED {len(plan)} replies")
    for p in plan:
        print(f"  -> {p['email']:<38} {p['lines']} lines  {p['reply_subject'][:46]}")

    if args.dry:
        for p in plan:
            print("\n" + "=" * 74)
            print(f"TO: {p['email']}\nSUBJ: {p['reply_subject']}\n")
            print(p["body"])
        return 0

    if not plan:
        print("nothing to do")
        return 0

    print("Review only: use the guarded inbox workflow for approved decisions.")
    return 2


if __name__ == "__main__":
    sys.exit(main())
