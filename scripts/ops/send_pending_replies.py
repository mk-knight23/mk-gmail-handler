"""Archived courtesy / interest replies (DISABLED — review only).

This script used to drive the Gmail UI over CDP and click Send for a hard-coded
list of recipients. It bypassed STOP/pause/mode, wrote no send_intents row and
no send_ledger row, and re-sent recipients already recorded in
``scripts/ops/record_manual_sends.py``. It now refuses to run; live sends must
go through the guarded inbox workflow (``scripts/ops/hourly_scan.py`` →
``reconcile.guarded_send`` → ``BrowserMailer.reply`` with ``can_send``).

    ./.venv/bin/python scripts/ops/send_pending_replies.py   # prints and exits 2
"""
from __future__ import annotations

import sys
from urllib.parse import quote

SIG = ("https://mkazi.live/ | https://github.com/mk-knight23 | "
       "https://www.linkedin.com/in/kazi-musharraf/")

REPLIES = [
    (
        "nstmarie@trisearch.com",
        "Application Follow Up",
        """Hello,

Thank you for following up and for the candid update on the Senior Engineer, AI/ML role — I appreciate you closing the loop properly.

If a comparable AI or LLM engineering role comes up on your side, I would welcome the chance to be considered. My recent work centres on LLM applications, agent systems and workflow automation.

For reference: """ + SIG + """

Thanks again for your time.

Best regards,
Kazi Musharraf""",
    ),
    (
        "cjordan@neeljym.com",
        "Full Stack Developer",
        """Hello,

Thank you for the update on the Full Stack Developer role and for letting me know directly.

I would be glad to be considered for future openings that lean more heavily on AI or LLM engineering, which is where my recent work is concentrated.

For reference: """ + SIG + """

Wishing you and the team well.

Best regards,
Kazi Musharraf""",
    ),
    (
        "sarina.malik@auterion.com",
        "Information about your application to Auterion",
        """Hi Sarina,

Thank you for taking the time to review my application and for the clear update — I appreciate it.

I remain genuinely interested in Auterion's work on autonomous systems. If a role opens where LLM applications, agent systems or automation engineering are central, I would welcome the chance to be reconsidered.

For reference: """ + SIG + """

Best regards,
Kazi Musharraf""",
    ),
    (
        "talent.team007@24-mag.com",
        "Forward Deployed Engineer",
        """Hello,

Thank you for reaching out about the Forward Deployed Engineer opportunities — I am interested in learning more.

I am an AI engineer working on LLM applications, agent systems and automation, and I am open to remote and international engagements.

Could you share the role scope, the contract terms, and which client or domain the work sits in? That would help me confirm fit quickly.

For reference: """ + SIG + """

Best regards,
Kazi Musharraf""",
    ),
]


def dismiss(page) -> None:
    try:
        page.evaluate(
            "() => { const e=document.querySelector('#link_enable_notifications_hide'); if(e) e.click(); }")
    except Exception:
        pass


def send_one(page, from_email: str, subject_hint: str, body: str) -> str:
    """Manual reference only — never called by ``main`` (which refuses to send)."""
    page.goto(f"https://mail.google.com/mail/u/0/#search/{quote('from:' + from_email, safe='')}",
              wait_until="load", timeout=90000)
    for _ in range(16):
        page.wait_for_timeout(1000)
        if page.locator("tr.zA").count():
            break
    rows = page.locator("tr.zA")
    if rows.count() == 0:
        return "no message found"
    dismiss(page)
    # JS click bypasses any overlay that intercepts pointer events
    page.evaluate("() => { const r=document.querySelector('tr.zA'); if(r) r.click(); }")
    page.wait_for_timeout(6000)
    dismiss(page)
    try:
        page.get_by_role("button", name="Reply", exact=True).first.click(timeout=12000)
    except Exception:
        return "no reply button"
    page.wait_for_timeout(3000)
    ed = page.locator('div[aria-label="Message Body"]').last
    ed.click()
    page.wait_for_timeout(500)
    ed.type(body, delay=5)
    page.wait_for_timeout(1200)
    if len(ed.inner_text()) < 200:
        return "body did not type"
    page.locator("div.T-I.aoO").last.click(timeout=15000)
    page.wait_for_timeout(8000)
    if page.evaluate("() => document.body.innerText.includes('Message sent')"):
        return "SENT"
    return "send unconfirmed"


def main() -> int:
    # Archived template list without approved inbound decision IDs: the old click
    # path bypassed every hold and could replay uncertain sends.
    print(f"Review only: {len(REPLIES)} archived replies. Use the guarded inbox workflow.")
    return 2


if __name__ == "__main__":
    sys.exit(main())
