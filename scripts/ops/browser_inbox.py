"""Read the Gmail inbox through the already-authenticated browser session.

This is the interim read-only channel used while the Gmail API OAuth client is
unavailable. It attaches to the existing Chrome over CDP, opens Gmail, and
scrapes the message list. It never clicks anything destructive, never marks
anything read, and never closes the browser.

Usage:
    python scripts/browser_inbox.py [--max 100] [--out PATH]
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "data" / "inbox_snapshot.json"
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from gmail_handler.google.browser_mail import cdp_url  # noqa: E402

# Text Gmail (or an edge WAF) shows when it throttles or blocks a scraper.
INTERSTITIAL_PHRASES = (
    "unusual traffic",
    "too many requests",
    "rate limit",
    "we're sorry",
    "automated queries",
)


def detect_interstitial(text: str) -> str:
    """Return the matched interstitial phrase (or '') for a page-text blob."""
    low = (text or "").lower()
    for phrase in INTERSTITIAL_PHRASES:
        if phrase in low:
            return phrase
    return ""


def _page_text(page) -> str:
    try:
        return page.inner_text("body")[:6000]
    except Exception:
        return ""


def _blocked_result(page, text: str) -> dict:
    phrase = detect_interstitial(text)
    if not phrase:
        return {}
    return {"ok": False, "error": f"gmail rate limited / blocked: {phrase}",
            "url": getattr(page, "url", ""), "scraped_at": time.time()}

EXTRACT_JS = """
() => {
  const rows = [];
  document.querySelectorAll('tr.zA').forEach(tr => {
    const fromEl = tr.querySelector('.yW span[email], .yX span[email], span[email]');
    const email = fromEl ? fromEl.getAttribute('email') : '';
    const name = fromEl ? (fromEl.getAttribute('name') || fromEl.textContent.trim()) : '';
    const subjEl = tr.querySelector('span.bog');
    const subject = subjEl ? subjEl.textContent.trim() : '';
    const snipEl = tr.querySelector('span.y2');
    const snippet = snipEl ? snipEl.textContent.trim() : '';
    const dateEl = tr.querySelector('td.xW span');
    const date = dateEl ? (dateEl.getAttribute('title') || dateEl.textContent.trim()) : '';
    const unread = tr.classList.contains('zE');
    const attach = !!tr.querySelector('.aQy, .brb, .aZo');
    const id = tr.getAttribute('data-legacy-thread-id') || tr.id || '';
    if (subject || name || email) {
      rows.push({id, email, name, subject, snippet, date, unread, attach});
    }
  });
  return rows;
}
"""

ACCOUNT_JS = """
() => {
  const el = document.querySelector('a[aria-label*="Google Account"], a[href*="SignOutOptions"]');
  const t = el ? (el.getAttribute('aria-label') || el.textContent || '') : '';
  const m = t.match(/[\\w.+-]+@[\\w.-]+/);
  return m ? m[0] : '';
}
"""


COUNT_JS = """
() => {
  const m = document.body.innerText.match(/\\d[\\d,]*\\s+of\\s+[\\d,]+/);
  if (m) return m[0];
  const m2 = document.body.innerText.match(/([\\d,]+)\\s+results?/i);
  return m2 ? m2[0] : '';
}
"""


def scrape(max_rows: int = 100, max_pages: int = 40,
           url: str = "https://mail.google.com/mail/u/0/#inbox",
           force_new: bool = False,
           cdp_port: int | str | None = None,
           cfg=None) -> dict:
    from playwright.sync_api import sync_playwright
    endpoint = cdp_url(cdp_port=cdp_port, cfg=cfg)
    p = sync_playwright().start()
    browser = p.chromium.connect_over_cdp(endpoint)
    ctx = browser.contexts[0]

    page = None
    if not force_new:
        for pg in ctx.pages:
            try:
                if "mail.google.com/mail/u/0/" in pg.url and "/h/" not in pg.url:
                    page = pg
                    break
            except Exception:
                continue
    created = False
    if page is None:
        page = ctx.new_page()
        created = True

    try:
        page.goto(url, wait_until="domcontentloaded", timeout=90000)
        page.wait_for_timeout(6000)
        try:
            page.wait_for_selector("tr.zA", timeout=30000)
        except Exception:
            pass

        account = ""
        try:
            account = page.evaluate(ACCOUNT_JS)
        except Exception:
            pass

        count_text = ""
        try:
            count_text = page.evaluate(COUNT_JS)
        except Exception:
            pass

        blocked = _blocked_result(page, _page_text(page))
        if blocked:
            if created:
                try:
                    page.close()
                except Exception:
                    pass
            return blocked

        rows: list[dict] = []
        seen: set[str] = set()
        pages = 0

        while len(rows) < max_rows and pages < max_pages:
            pages += 1
            batch = page.evaluate(EXTRACT_JS) or []
            if not batch:
                # An empty list is usually Gmail still rendering or a soft
                # throttle page; wait once and retry before giving up.
                time.sleep(2.0)
                blocked = _blocked_result(page, _page_text(page))
                if blocked:
                    if created:
                        try:
                            page.close()
                        except Exception:
                            pass
                    return blocked
                batch = page.evaluate(EXTRACT_JS) or []
            if not batch and pages > 1:
                break
            added = 0
            for r in batch:
                key = (r.get("id") or "") + "|" + (r.get("subject") or "") + "|" + (r.get("date") or "")
                if key in seen:
                    continue
                seen.add(key)
                rows.append(r)
                added += 1
            if len(rows) >= max_rows:
                break

            first_id = (batch[0].get("id") if batch else "") or ""
            first_subj = (batch[0].get("subject") if batch else "") or ""
            # Randomized pause between pages: Gmail throttles fast pagination.
            time.sleep(random.uniform(1.0, 2.0))
            blocked = _blocked_result(page, _page_text(page))
            if blocked:
                if created:
                    try:
                        page.close()
                    except Exception:
                        pass
                return blocked
            # Advance one page using Gmail's "Older" control.
            clicked = False
            try:
                older = page.locator('[aria-label="Older"]')
                if older.count() > 0:
                    older.first.click(timeout=8000)
                    clicked = True
            except Exception:
                clicked = False
            if not clicked:
                break

            # Wait for the list to actually change. Gmail's tr.id is a short
            # relative token like ":mk", so id+subject is the reliable signature.
            changed = False
            for _ in range(20):
                page.wait_for_timeout(600)
                new_first = page.evaluate(
                    "() => { const r=document.querySelector('tr.zA'); if(!r) return '';"
                    " const s=r.querySelector('span.bog');"
                    " return (r.id||'') + '|' + (s?s.textContent.trim():''); }"
                )
                if new_first and new_first != f"{first_id}|{first_subj}":
                    changed = True
                    break
            if not changed:
                blocked = _blocked_result(page, _page_text(page))
                if blocked:
                    if created:
                        try:
                            page.close()
                        except Exception:
                            pass
                    return blocked
                break

        result = {
            "ok": True,
            "account": account,
            "url": page.url,
            "created_tab": created,
            "total_scraped": len(rows),
            "count_text": count_text,
            "unread": sum(1 for r in rows if r.get("unread")),
            "rows": rows[:max_rows],
            "scraped_at": time.time(),
        }
        if created:
            # Close only the tab we opened; the shared browser stays alive.
            try:
                page.close()
            except Exception:
                pass
        return result
    except Exception as exc:                                # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=100)
    ap.add_argument("--pages", type=int, default=40)
    ap.add_argument("--url", default="https://mail.google.com/mail/u/0/#inbox")
    ap.add_argument("--fresh", action="store_true")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument(
        "--cdp-port",
        type=int,
        default=None,
        help="Chrome DevTools Protocol port (or set MK_CDP_PORT; default 9222)",
    )
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)

    cfg = None
    if args.cdp_port is None and not os.environ.get("MK_CDP_PORT", "").strip():
        if os.environ.get("MK_HANDLER_CONFIG") or (ROOT / "config.yaml").exists():
            try:
                from gmail_handler.config import load_config
                cfg = load_config()
            except Exception:
                cfg = None

    result = scrape(max_rows=args.max, max_pages=args.pages, url=args.url,
                    force_new=args.fresh, cdp_port=args.cdp_port, cfg=cfg)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False))

    if not result.get("ok"):
        print("SCRAPE FAILED:", result.get("error"))
        sys.stdout.flush()
        os._exit(1)

    print(f"account: {result['account'] or '(not detected)'}")
    print(f"url: {result['url']}")
    print(f"scraped: {result['total_scraped']}  unread: {result['unread']}")
    print(f"saved: {out}")
    print()
    for r in result["rows"][:15]:
        flag = "*" if r["unread"] else " "
        print(f"{flag} {r['name'][:28]:<28} | {r['subject'][:58]:<58} | {r['date'][:22]}")
    sys.stdout.flush()
    # Exit without Playwright teardown so the shared Chrome is never closed.
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
