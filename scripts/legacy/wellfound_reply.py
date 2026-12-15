#!/usr/bin/env python3
"""Send replies inside Wellfound's message threads.

Wellfound conversations are not email — the recruiter messages sit behind
no-reply@remail.wellfound.com, so the reply has to happen in the web app.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
BATCH = ROOT / "data" / "wellfound_replies.json"
STATE = ROOT / "data" / "wellfound_sent.json"


def main() -> int:
    dry = "--dry" in sys.argv
    batch = json.loads(BATCH.read_text())
    done = json.loads(STATE.read_text()) if STATE.exists() else {}

    p = sync_playwright().start()
    b = p.chromium.connect_over_cdp("http://127.0.0.1:9222")
    ctx = b.contexts[0]
    page = ctx.new_page()
    results = []

    for item in batch:
        key = item["company"]
        if key in done:
            print(f"SKIP  {key} (already sent)")
            continue
        if dry:
            print(f"DRY   {key} -> {item['url']}")
            continue
        try:
            page.goto(item["url"], wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(6000)

            box = page.locator("textarea[name=response]")
            # The composer can take a few more seconds to hydrate; poll for it.
            for _ in range(12):
                if box.count() > 0:
                    break
                page.wait_for_timeout(1500)
            if box.count() == 0:
                results.append((key, "no composer"))
                print(f"FAIL  {key}: no composer")
                continue
            box.first.click(timeout=8000)
            box.first.fill(item["body"])
            page.wait_for_timeout(800)

            typed = box.first.input_value()
            if len(typed.strip()) < 80:
                results.append((key, "body did not register"))
                print(f"FAIL  {key}: body did not register")
                continue

            # The send control is labelled with the recruiter's name.
            sent = False
            for sel in (f'button:has-text("Reply to {item["recruiter"]}")',
                        'button:has-text("Reply to")'):
                try:
                    btn = page.locator(sel)
                    if btn.count() > 0:
                        btn.first.click(timeout=10000)
                        sent = True
                        break
                except Exception:
                    continue
            page.wait_for_timeout(3500)

            # Verify: the composer should clear, or the text appears in thread.
            after = box.first.input_value() if box.count() else ""
            body_now = page.evaluate("() => document.body.innerText")
            ok = (after.strip() == "") or ("Hi " + item["recruiter"]) in body_now
            results.append((key, "sent" if ok else "unconfirmed"))
            print(f"{'SENT ' if ok else '??   '} {key:<30} cleared={after.strip()==''}")
            if ok:
                done[key] = {"url": item["url"], "at": __import__("time").time()}
                STATE.write_text(json.dumps(done, indent=2))
        except Exception as exc:                            # noqa: BLE001
            results.append((key, f"error: {str(exc)[:80]}"))
            print(f"ERR   {key}: {str(exc)[:100]}")

    print("\n=== SUMMARY ===")
    for k, v in results:
        print(f"  {k:<32} {v}")
    page.close()
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
