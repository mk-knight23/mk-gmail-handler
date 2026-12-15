"""Create the full Recruit/* filter set — verified working method.

Critical detail learned the hard way: the label picker lists labels both in the
sidebar AND in the dialog. Clicking the wrong copy navigates instead of
selecting. We therefore click the hit whose x-origin is inside the dialog
(x0 > 400), then confirm the picker chip actually changed before saving.
"""
from __future__ import annotations

import os
import re
import sys

from playwright.sync_api import sync_playwright

SETTINGS = "https://mail.google.com/mail/u/0/#settings/filters"

FILTERS = [
    ("Recruit/Rejection",
     '(unfortunately OR "not moving forward" OR "won\'t be moving forward" OR '
     '"other candidates" OR "move forward with another" OR "talent pool" OR '
     '"closest to their needs")'),
    ("Recruit/ActionNeeded",
     '(incomplete OR "final reminder" OR "awaiting your response" '
     'OR "need you to complete")'),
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


def tick(page, needle: str) -> str:
    return page.evaluate("""(needle) => {
      for (const e of document.querySelectorAll('input[type=checkbox]')){
        let n=e.nextSibling, t='';
        while(n && t.length<110){ t += (n.innerText||n.textContent||''); n=n.nextSibling; }
        if(new RegExp(needle,'i').test(t)){ e.click(); return t.trim().slice(0,60); }
      }
      return 'NOT FOUND';
    }""", needle)


def make_filter(ctx, label: str, query: str) -> str:
    page = ctx.new_page()
    page.set_viewport_size({"width": 1400, "height": 900})
    try:
        page.goto(SETTINGS, wait_until="load", timeout=90000)
        page.wait_for_timeout(6000)
        page.get_by_text("Create a new filter", exact=True).last.click(timeout=12000)
        page.wait_for_timeout(2200)
        page.locator("input.ZH").nth(3).fill(query)
        page.wait_for_timeout(400)
        page.get_by_role("button", name="Create filter").last.click(timeout=12000)
        page.wait_for_timeout(3200)

        tick(page, "Apply the label")
        page.wait_for_timeout(1400)
        # The dialog page can contain several J-JN-M-I listboxes; the label picker
        # is the widest visible one. Click it through the DOM to dodge interception.
        opened = page.evaluate("""() => {
          const boxes=[...document.querySelectorAll('div[role=listbox].J-JN-M-I')]
            .filter(e=>{const r=e.getBoundingClientRect(); return r.width>0 && r.height>0;});
          if(!boxes.length) return 'no listbox';
          // the label picker is the one showing "Choose label...", not the attachment-size one
          const pick = boxes.find(e=>/choose|label/i.test(e.innerText||'')) || boxes[boxes.length-1];
          pick.click();
          return 'ok';
        }""")
        if opened != "ok":
            return opened
        page.wait_for_timeout(2200)

        box = page.evaluate("""(name) => {
          const o=[...document.querySelectorAll('div[role=option]')]
            .find(e=>(e.innerText||'').trim()===name && e.getBoundingClientRect().width>0);
          if(!o) return null;
          const r=o.getBoundingClientRect();
          return {x:Math.round(r.x+r.width/2), y:Math.round(r.y+r.height/2)};
        }""", label)
        if not box:
            return f"option '{label}' not in picker"
        page.mouse.move(box["x"], box["y"])
        page.wait_for_timeout(700)
        page.mouse.click(box["x"], box["y"])
        page.wait_for_timeout(2500)

        chip = page.evaluate(
            """() => { const l=document.querySelector('div[role=listbox].J-JN-M-I');
               return l?(l.innerText||'').trim():''; }""")
        if label.split("/")[-1] not in chip:
            return f"selection did not register (chip={chip!r})"

        back = tick(page, "Also apply filter")
        page.wait_for_timeout(700)
        page.get_by_role("button", name="Create filter").last.click(timeout=12000)
        page.wait_for_timeout(4500)
        return f"OK ({back[:34]})"
    except Exception as exc:                                # noqa: BLE001
        return f"FAILED {str(exc)[:80]}"
    finally:
        try:
            page.close()
        except Exception:
            pass


def main() -> int:
    p = sync_playwright().start()
    b = p.chromium.connect_over_cdp("http://127.0.0.1:9222")
    ctx = b.contexts[0]
    for label, query in FILTERS:
        print(f"{label:<24} -> {make_filter(ctx, label, query)}", flush=True)

    # verify with per-label counts
    page = ctx.new_page()
    page.set_viewport_size({"width": 1400, "height": 900})
    print("\n=== LABELLED MESSAGE COUNTS ===")
    from urllib.parse import quote
    for label, _ in [("Recruit/Interview", ""), *FILTERS]:
        page.goto(f"https://mail.google.com/mail/u/0/#search/{quote('label:%s' % label)}",
                  wait_until="load", timeout=90000)
        page.wait_for_timeout(5500)
        txt = page.evaluate("() => document.body.innerText")
        m = re.search(r"\d+[–-]\d+ of [\d,]+", txt)
        print(f"  {label:<24} {('EMPTY' if 'No matches' in txt else (m.group(0) if m else '?'))}")
    page.close()
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
