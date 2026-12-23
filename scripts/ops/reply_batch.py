#!/usr/bin/env python3
"""Send a curated batch of replies, with guards and post-send verification.

Usage:
    ./.venv/bin/python scripts/reply_batch.py [--dry] [--file data/reply_batch.json]

Guards, in order:
  * STOP file / paused
  * 24h per-recipient cooldown + identical-thread check (send_ledger)
  * explicit skip list
After sending, re-reads the Gmail Sent folder and reconciles what actually left.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from gmail_handler.config import load_config                      # noqa: E402
from gmail_handler.db import audit, init_db, kv_get                # noqa: E402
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

    from gmail_handler.google.browser_mail import BrowserMailer
    results = []
    with BrowserMailer(verbose=False) as mailer:
        for p in plan:
            res = mailer.reply(from_email=p["email"], subject_hint=p["subject"],
                               body=p["body"], mode="send")
            outcome = "sent" if (res.ok and res.mode == "sent") else "failed"
            results.append({**p, "outcome": outcome, "detail": res.detail})
            print(f"  {outcome:<7} {p['email']:<38} {res.detail[:60]}")

            idem = "batch:v1:" + hashlib.sha256(
                (p["email"] + p["subject"]).encode()).hexdigest()[:24]
            conn.execute(
                """INSERT OR IGNORE INTO decisions
                   (idempotency_key, message_id, thread_id, category, action, confidence,
                    reasons, subject, body, status, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (idem, idem, idem, "manual_batch", "send", 1.0,
                 json.dumps([res.detail]), p["reply_subject"], p["body"],
                 outcome, time.time(), time.time()))
            if outcome == "sent":
                conn.execute(
                    """INSERT INTO send_ledger(decision_id, sent_at, to_addr, thread_id,
                       gmail_message_id, subject, body_hash)
                       VALUES ((SELECT id FROM decisions WHERE idempotency_key=?),
                               ?,?,?,?,?,?)""",
                    (idem, time.time(), p["email"], idem, "", p["reply_subject"],
                     hashlib.sha256(p["body"].encode()).hexdigest()))
            audit(conn, "batch", outcome, p["email"], {"detail": res.detail})

    # ---- verify against Gmail's Sent folder -----------------------------
    snap = ROOT / "data" / "batch_sent_check.json"
    subprocess.run([
        str(ROOT / ".venv" / "bin" / "python"), str(ROOT / "scripts" / "ops" / "browser_inbox.py"),
        "--url", "https://mail.google.com/mail/u/0/#search/in%3Asent%20newer_than%3A1d",
        "--max", "30", "--pages", "1", "--fresh", "--out", str(snap),
    ], cwd=str(ROOT), capture_output=True, text=True, timeout=300)

    sent = []
    if snap.exists():
        sent = [(r.get("email", "").lower(), hourly._norm_subj(r.get("subject", "")))
                for r in json.loads(snap.read_text()).get("rows", [])]
    print("\n=== VERIFIED IN GMAIL SENT FOLDER ===")
    for p in results:
        hit = any(e == p["email"].lower()
                  and s == hourly._norm_subj(p["reply_subject"]) for e, s in sent)
        print(f"  {'YES' if hit else 'no ':>3}  {p['email']:<38} {p['reply_subject'][:42]}")
    print(f"\nsent folder total (24h): {len(sent)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
