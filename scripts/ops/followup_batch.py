"""Follow-up replies: conversations where the recruiter wrote AGAIN after our last reply.

These addresses are already in send_ledger (we answered them once), so the
courtesy_batch skip-check does not apply — each entry here targets a brand-new
inbound message that came after our previous reply.

    ./.venv/bin/python scripts/ops/followup_batch.py
"""
from __future__ import annotations

import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from courtesy_batch import DB, record, send_one, SIG, SIGN  # noqa: E402

TARGETS = [
    ("Meriam@thefrenchsourcer.com", """Hi Meriam,

Thank you for the update and for reviewing my application for the Senior Platform Engineer role — I appreciate you taking the time to explain.

I'd be glad to stay in touch. I'll keep an eye on jobs.thefrenchsourcer.com, and if a role opens that matches LLM applications, agent systems or platform engineering, I'd welcome the chance to be considered.

""" + SIGN + "\n" + SIG),

    ("applications@revelit.com", """Hello,

Thank you for the note. Here are the four answers:

1. Yes — I do require sponsorship to work in the U.S.
2. Pune, India (IST).
3. Yes, open to relocating with visa sponsorship.
4. Email works best for me for now.

""" + SIGN + "\n" + SIG),

    ("jbermudez@scaledcognition.com", """Hi Jael,

Thanks for letting me know — I appreciate you closing the loop.

If something opens at Scaled Cognition that leans on LLM applications, agent systems or automation engineering, I'd be glad to be considered.

""" + SIGN + "\n" + SIG),

    ("lirizarry@rustbeltresources.com", """Hello,

Thank you for taking the time to review my application — I appreciate the courteous update.

I'd be glad to stay in touch for future AI/ML engineering roles.

""" + SIGN + "\n" + SIG),

    ("katie.lange@protem.pro", """Hi Katie,

Thanks for the update — I appreciate you letting me know.

If a similar role opens on your side, I'd be glad to be considered.

""" + SIGN + "\n" + SIG),

    ("rob@rnb-consultancy.com", """Hi Rob,

Thanks for confirming — glad to have applications in for the Founding Engineer (Full-Stack) – SMB AI Agents role and the other RNB roles.

I'm an AI engineer working on LLM applications, agent systems and automation engineering, and remain keen on the Founding Engineer AI Agents positions.

""" + SIGN + "\n" + SIG),

    ("vardhan@scisolutionsglobal.com", """Hi Vardhan,

Thanks for reaching out. I'm based in Pune, India (IST) and I would require visa sponsorship.

My updated profile and resume are at https://mkazi.live/ — happy to send the resume file on request.

""" + SIGN + "\n" + SIG),
]


def main() -> int:
    conn = sqlite3.connect(DB)
    done_file = Path(__file__).resolve().parents[2] / "data" / "followup_done.txt"
    done = set(done_file.read_text().split()) if done_file.exists() else set()
    sent = failed = 0
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = p.chromium.connect_over_cdp("http://127.0.0.1:9222")
        ctx = b.contexts[0]

        def pick_page():
            for pg in ctx.pages:
                if "mail.google.com" in pg.url:
                    return pg
            pg = ctx.new_page()
            pg.set_viewport_size({"width": 1400, "height": 900})
            return pg

        page = pick_page()
        for addr, body in TARGETS:
            if addr in done:
                print(f"{addr:<42} skip (done)", flush=True)
                continue
            try:
                res = send_one(page, addr, body)
            except Exception as exc:                            # noqa: BLE001
                if "closed" in str(exc).lower():
                    try:
                        page = pick_page()
                        res = send_one(page, addr, body)
                    except Exception as exc2:                    # noqa: BLE001
                        res = f"FAILED {str(exc2)[:60]}"
                else:
                    res = f"FAILED {str(exc)[:60]}"
            print(f"{addr:<42} {res}", flush=True)
            if res == "SENT":
                record(conn, addr, body)
                done.add(addr)
                done_file.write_text("\n".join(sorted(done)) + "\n")
                sent += 1
            else:
                failed += 1
    print(f"summary: sent={sent} failed={failed}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
