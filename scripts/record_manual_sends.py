"""Record today's manual UI sends in the send_ledger.

The ledger is the duplicate-prevention source of truth. Replies sent by hand
(through the browser, not the pipeline) must still be recorded or the hourly
job will send a second reply to the same person.
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from gmail_handler.config import load_config  # noqa: E402
from gmail_handler.db import init_db  # noqa: E402

SENT_TODAY = [
    ("conversation-9071302_bc4de409340d12772fce238a65614@remail.wellfound.com",
     "Re: Kazi and GF-ACCORD AI", "interview_invitation"),
    ("nstmarie@trisearch.com", "Re: Application Follow Up", "rejection"),
    ("cjordan@neeljym.com", "Re: Full Stack Developer", "rejection"),
    ("sarina.malik@auterion.com",
     "Re: Information about your application to Auterion", "rejection"),
    ("talent.team007@24-mag.com", "Re: Forward Deployed Engineer", "recruiter_interest"),
    ("jbermudez@scaledcognition.com",
     "Re: Update on your application to Scaled Cognition", "rejection"),
    ("svc_recruiting@claycorp.com",
     "Re: Clayco Update - Integrations Engineer", "rejection"),
    ("talent.team009@24-mag.com",
     "Re: Junior Machine Learning Engineer", "recruiter_interest"),
]


def main() -> int:
    cfg = load_config(reload=True)
    conn = init_db(cfg.db_path)
    now = int(time.time())
    added = 0

    for addr, subject, category in SENT_TODAY:
        if conn.execute("SELECT 1 FROM send_ledger WHERE to_addr=?", (addr,)).fetchone():
            print(f"  already recorded: {addr}")
            continue

        key = f"manual:v1:{hashlib.sha256(addr.encode()).hexdigest()[:16]}"
        cur = conn.execute(
            """INSERT INTO decisions
               (idempotency_key, message_id, thread_id, category, action, confidence,
                reasons, template, subject, body, status, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (key, key, key, category, "reply", 1.0,
             json.dumps(["sent manually via browser UI during sweep"]),
             None, subject, None, "sent", now, now),
        )
        decision_id = cur.lastrowid
        conn.execute(
            """INSERT INTO send_ledger
               (decision_id, sent_at, to_addr, thread_id, gmail_message_id, subject, body_hash)
               VALUES (?,?,?,?,?,?,?)""",
            (decision_id, now, addr, "", "", subject,
             hashlib.sha256(subject.encode()).hexdigest()[:16]),
        )
        added += 1

    conn.commit()
    total = conn.execute("SELECT COUNT(*) c FROM send_ledger").fetchone()["c"]
    print(f"added={added} total_ledger_rows={total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
