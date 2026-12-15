"""Bulk-apply Recruit/* labels using Gmail's search + select-all + label menu.

More reliable than the filter dialog: it operates on the real result set and
handles pagination via "Select all conversations that match this search".
"""
from __future__ import annotations

import os
import sys
from urllib.parse import quote

from playwright.sync_api import sync_playwright

BUCKETS = [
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


def apply_bucket(page, label: str, query: str) -> str:
    page.goto(f"https://mail.google.com/mail/u/0/#search/{quote(query)}",
              wait_until="load", timeout=90000)
    for _ in range(15):
        page.wait_for_timeout(1000)
        if page.locator("tr.zA").count():
            break
    n = page.locator("tr.zA").count()
    if n == 0:
        return "0 results"

    # select all on page
    page.locator("[role=checkbox]").first.click(timeout=10000)
    page.wait_for_timeout(2000)

    # promote to "select all matching this search" when paginated
    page.evaluate("""() => {
      const a=[...document.querySelectorAll('span,a')]
        .find(e=>/Select all \\d+ conversations that match/.test(e.innerText||''));
      if(a) a.click();
    }""")
    page.wait_for_timeout(2500)

    # toolbar -> More options -> Label -> choose
    clicked = page.evaluate("""() => {
      const b=document.querySelector('[aria-label="More email options"]');
      if(!b) return 'no more button';
      b.click(); return 'ok';
    }""")
    if clicked != "ok":
        return clicked
    page.wait_for_timeout(2000)

    sub = page.evaluate("""() => {
      const items=[...document.querySelectorAll('[role=menuitem], .J-N, div[role=menu] div')];
      const l=items.find(e=>/^label/i.test((e.innerText||'').trim()));
      if(!l) return 'no label item: ' + items.slice(0,8).map(e=>(e.innerText||'').trim()).join('|');
      l.click(); return 'ok';
    }""")
    page.wait_for_timeout(2000)

    picked = page.evaluate("""(name) => {
      const items=[...document.querySelectorAll('[role=menuitem], .J-N, div')];
      const short=name.split('/').pop();
      const t=items.find(e=>((e.innerText||'').trim())===name)
           || items.find(e=>((e.innerText||'').trim())===short);
      if(t){ t.click(); return 'ok'; }
      return 'not found';
    }""", label)
    page.wait_for_timeout(2500)
    return f"{n} rows, more={clicked}, sub={sub}, label={picked}"


def main() -> int:
    p = sync_playwright().start()
    b = p.chromium.connect_over_cdp("http://127.0.0.1:9222")
    ctx = b.contexts[0]
    page = ctx.new_page()
    page.set_viewport_size({"width": 1400, "height": 900})

    for label, query in BUCKETS:
        try:
            print(f"{label:<26} -> {apply_bucket(page, label, query)}", flush=True)
        except Exception as exc:                            # noqa: BLE001
            print(f"{label:<26} -> FAILED {str(exc)[:100]}", flush=True)

    page.close()
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
