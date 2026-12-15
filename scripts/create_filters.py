"""Create Gmail filters that label + back-fill the recruitment mailbox.

Verified working against this Gmail build:
  * filter criteria live in input.ZH (index 3 = "Has the words")
  * the label picker is a custom div[role=listbox].J-JN-M-I, NOT a <select>
  * "Also apply filter to N matching conversations" back-fills existing mail
"""
from __future__ import annotations

import os
import sys

from playwright.sync_api import sync_playwright

SETTINGS = "https://mail.google.com/mail/u/0/#settings/filters"

FILTERS = [
    ("Recruit/Interview", 'subject:interview OR subject:assessment'),
    ("Recruit/Rejection",
     '(unfortunately OR "not moving forward" OR "won\'t be moving forward" OR '
     '"other candidates" OR "move forward with another" OR "talent pool" OR '
     '"closest to their needs")'),
    ("Recruit/ActionNeeded",
     '(incomplete OR "final reminder" OR "*** reminder" OR "awaiting your response")'),
    ("Recruit/Admin", '("verification code" OR "security code" OR "EEO survey")'),
    ("Recruit/Alerts",
     '(from:ziprecruiter.com OR from:glassdoor.com OR from:indeed.com OR '
     'from:linkedin.com OR from:monster.com)'),
    ("Recruit/Bounced", '("delivery status" OR "address not found" OR "undeliverable")'),
    ("Recruit/Acknowledged",
     '("thank you for applying" OR "thanks for applying" OR "application received" OR '
     '"application is complete" OR "thank you for your interest" OR "application submitted" OR '
     '"successfully submitted")'),
]


def tick_by_text(page, needle: str) -> str:
    return page.evaluate("""(needle) => {
      for (const e of document.querySelectorAll('input[type=checkbox]')){
        let n=e.nextSibling, t='';
        while(n && t.length<100){ t += (n.innerText||n.textContent||''); n=n.nextSibling; }
        if(new RegExp(needle,'i').test(t)){ e.click(); return t.trim().slice(0,60); }
      }
      return 'not found';
    }""", needle)


def create_filter(page, label: str, query: str) -> str:
    page.goto(SETTINGS, wait_until="load", timeout=90000)
    page.wait_for_timeout(5500)
    page.get_by_text("Create a new filter", exact=True).last.click(timeout=12000)
    page.wait_for_timeout(2200)
    page.locator("input.ZH").nth(3).fill(query)
    page.wait_for_timeout(400)
    page.get_by_role("button", name="Create filter").last.click(timeout=12000)
    page.wait_for_timeout(3200)

    tick_by_text(page, "Apply the label")
    page.wait_for_timeout(1200)
    page.locator("div[role=listbox].J-JN-M-I").first.click(timeout=10000)
    page.wait_for_timeout(2000)
    picked = page.evaluate("""(name) => {
      const items=[...document.querySelectorAll('.J-N, [role=option], .J-LC')];
      const t=items.find(e=>((e.innerText||'').trim())===name);
      if(t){ t.click(); return 'ok'; }
      return 'not found';
    }""", label)
    page.wait_for_timeout(1800)

    backfill = tick_by_text(page, "Also apply filter")
    page.wait_for_timeout(600)
    page.get_by_role("button", name="Create filter").last.click(timeout=12000)
    page.wait_for_timeout(4000)
    return f"label={picked} backfill={backfill[:38]}"


def main() -> int:
    p = sync_playwright().start()
    b = p.chromium.connect_over_cdp("http://127.0.0.1:9222")
    ctx = b.contexts[0]
    page = ctx.new_page()
    page.set_viewport_size({"width": 1400, "height": 900})

    for label, query in FILTERS:
        try:
            print(f"{label:<26} -> {create_filter(page, label, query)}", flush=True)
        except Exception as exc:                            # noqa: BLE001
            print(f"{label:<26} -> FAILED {str(exc)[:90]}", flush=True)

    # verify
    page.goto(SETTINGS, wait_until="load", timeout=90000)
    page.wait_for_timeout(6000)
    txt = page.evaluate("() => document.body.innerText")
    print("\n=== VERIFY: filters now on the account ===")
    for label, query in FILTERS:
        key = query.split(" OR ")[0].replace('"', "").replace("subject:", "")[:22]
        print(f"  {label:<26} present={key.lower() in txt.lower()}")
    page.close()
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
