#!/usr/bin/env python3
"""Reply inside ZipRecruiter conversation threads.

ZipRecruiter recruiter messages are not reachable by email (they come from
seekerteam@/alerts@ robot addresses), so replies must happen in the web app.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
BATCH = ROOT / "data" / "ziprecruiter_replies.json"
STATE = ROOT / "data" / "ziprecruiter_sent.json"

SEND_JS = """() => {
  const ta = document.querySelector('textarea[name=Message]');
  if (!ta) return 'no-textarea';
  let c = ta;
  for (let i = 0; i < 5 && c; i++) {
    c = c.parentElement;
    if (c && c.querySelectorAll('button').length) break;
  }
  const btns = [...c.querySelectorAll('button')];
  if (!btns.length) return 'no-button';
  btns[btns.length - 1].click();
  return 'clicked';
}"""


def main() -> int:
    dry = "--dry" in sys.argv
    batch = json.loads(BATCH.read_text())
    done = json.loads(STATE.read_text()) if STATE.exists() else {}

    p = sync_playwright().start()
    b = p.chromium.connect_over_cdp("http://127.0.0.1:9222")
    ctx = b.contexts[0]
    page = ctx.new_page()
    page.set_viewport_size({"width": 1400, "height": 900})
    page.goto("https://www.ziprecruiter.com/candidate/messages",
              wait_until="domcontentloaded", timeout=90000)
    page.wait_for_timeout(9000)

    results = []
    for item in batch:
        name = item["name"]
        if name in done:
            print(f"SKIP  {name} (already sent)")
            continue
        if dry:
            print(f"DRY   {name}")
            continue
        try:
            page.get_by_role("button", name=name).first.click(timeout=10000)
            page.wait_for_timeout(3500)

            box = page.locator("textarea[name=Message]")
            if box.count() == 0:
                results.append((name, "no composer")); print(f"FAIL  {name}: no composer"); continue
            box.first.click(timeout=8000)
            box.first.fill(item["body"])
            page.wait_for_timeout(900)
            if len(box.first.input_value().strip()) < 80:
                results.append((name, "body not registered")); print(f"FAIL  {name}: body"); continue

            click = page.evaluate(SEND_JS)
            page.wait_for_timeout(4000)
            cleared = box.count() == 0 or box.first.input_value().strip() == ""
            body = page.evaluate("() => document.body.innerText")
            ok = cleared and ("Hi " + name.split()[0]) in body
            results.append((name, "sent" if ok else f"unconfirmed ({click})"))
            print(f"{'SENT ' if ok else '??   '} {name:<22} click={click} cleared={cleared}")
            if ok:
                done[name] = {"at": time.time()}
                STATE.write_text(json.dumps(done, indent=2))
        except Exception as exc:                            # noqa: BLE001
            results.append((name, f"error {str(exc)[:70]}"))
            print(f"ERR   {name}: {str(exc)[:90]}")

    print("\n=== SUMMARY ===")
    for k, v in results:
        print(f"  {k:<24} {v}")
    page.close()
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
