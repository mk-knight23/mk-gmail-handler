"""Send the outstanding courtesy / interest replies found in the sweep.

Drives the real Gmail UI over CDP (no API available). Each reply is verified
against Gmail's own "Message sent" confirmation before being recorded as sent,
so a silent failure can never masquerade as success.
"""
from __future__ import annotations

import os
import sys
import time
from urllib.parse import quote

from playwright.sync_api import sync_playwright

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
    p = sync_playwright().start()
    b = p.chromium.connect_over_cdp("http://127.0.0.1:9222")
    ctx = b.contexts[0]
    page = None
    for pg in ctx.pages:
        if "mail.google.com" in pg.url:
            page = pg
            break
    if page is None:
        page = ctx.new_page()
        page.set_viewport_size({"width": 1400, "height": 900})
    for from_email, subj, body in REPLIES:
        try:
            print(f"{from_email:<34} -> {send_one(page, from_email, subj, body)}", flush=True)
        except Exception as exc:                             # noqa: BLE001
            print(f"{from_email:<34} -> FAILED {str(exc)[:80]}", flush=True)
    page.close()
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
