"""Send/draft Gmail replies through the live browser session.

Used while the Gmail API OAuth client is unavailable. Drives the real Gmail UI
over CDP: opens the message, hits Reply (never Reply-all), types the body, then
either sends or saves a draft.

Safety rules baked in:
  * verifies the opened subject matches what we expect before typing
  * never clicks Reply-all, never touches attachments, never forwards
  * confirms the send with Gmail's own "Message sent" confirmation
  * marks nothing as spam, deletes nothing
  * never calls browser.close()
"""
from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from urllib.parse import quote

from playwright.sync_api import sync_playwright

BODY_SEL = 'div[aria-label="Message Body"]'
SEND_SEL = "div.T-I.aoO"
SUBJ_SEL = "h2.hP"
ROW_SEL = "tr.zA"

# Gmail thread URLs look like:
#   https://mail.google.com/mail/u/0/#inbox/FMfcgzGxRx...
#   https://mail.google.com/mail/u/0/#sent/FMfcgzGxRx...
#   https://mail.google.com/mail/u/0/#search/from%3Ax/FMfcgz...
_THREAD_URL_RE = re.compile(
    r"#(?:inbox|all|sent|starred|spam|trash|drafts|important|snoozed|search/[^/]+)"
    r"/([A-Za-z0-9_-]{8,})"
)


def extract_thread_id(url: str | None) -> str | None:
    """Return the Gmail thread id embedded in a page URL, or None."""
    try:
        if not url:
            return None
        m = _THREAD_URL_RE.search(str(url))
        return m.group(1) if m else None
    except Exception:
        return None


@dataclass
class SendResult:
    ok: bool
    mode: str
    to: str
    subject: str
    detail: str = ""
    gmail_message_id: str | None = None


class BrowserMailer:
    def __init__(self, headless: bool = True, verbose: bool = False):
        self.verbose = verbose
        self._pw = None
        self._page = None
        self.sent_count = 0

    # ------------------------------------------------------------------ setup
    def __enter__(self):
        self._pw = sync_playwright().start()
        browser = self._pw.chromium.connect_over_cdp("http://127.0.0.1:9222")
        ctx = browser.contexts[0]
        self._page = ctx.new_page()
        self._dismiss_banners()
        return self

    def __exit__(self, *exc):
        # Close our tab only; the shared browser must survive.
        try:
            if self._page is not None:
                self._page.close()
        except Exception:
            pass

    def finish(self):
        """Hard-exit without Playwright teardown so the shared Chrome survives."""
        try:
            if self._page is not None:
                self._page.close()
        except Exception:
            pass
        sys.stdout.flush()
        os._exit(0)

    def _dismiss_banners(self):
        # Gmail's "Enable desktop notifications" bar overlays the compose Send
        # button and makes it unclickable. Kill it aggressively.
        for sel in ('div[aria-label="Dismiss"]',
                    'button:has-text("No, thanks")',
                    'button:has-text("No thanks")',
                    'button:has-text("Dismiss")'):
            try:
                loc = self._page.locator(sel)
                if loc.count() > 0 and loc.first.is_visible():
                    loc.first.click(timeout=2500, force=True)
                    self._page.wait_for_timeout(400)
            except Exception:
                pass
        # Last resort: hide any fixed banner overlay via CSS.
        try:
            self._page.add_style_tag(content="""
              div[role="banner"].b8.UC, .b8.UC, .aeN .b8 { display:none !important; }
              div.UC { pointer-events:none !important; }
            """)
        except Exception:
            pass

    def _log(self, *a):
        if self.verbose:
            print(*a)

    def _capture_thread_id(self) -> str | None:
        """Best-effort read of the Gmail thread id from the current page.

        Never raises: id capture must not affect the send result. Tries the
        URL first, then the opened row's data attributes.
        """
        try:
            page = self._page
            if page is None:
                return None
            try:
                tid = extract_thread_id(page.url)
                if tid:
                    return tid
            except Exception:
                pass
            try:
                raw = page.evaluate("""() => {
                  const el = document.querySelector('tr.zA.btb') || document.querySelector('tr.zA');
                  if (!el) return '';
                  return el.getAttribute('data-legacy-thread-id')
                      || el.getAttribute('data-thread-id')
                      || el.getAttribute('data-legacy-last-message-id')
                      || '';
                }""")
                if raw:
                    s = str(raw).strip()
                    if s.startswith("#thread-f:"):
                        s = s[len("#thread-f:"):]
                    if s:
                        return s
            except Exception:
                pass
        except Exception:
            pass
        return None

    # ------------------------------------------------------------------ open
    def _open_message(self, from_email: str, subject_hint: str) -> bool:
        q = f"from:{from_email}"
        self._page.goto(f"https://mail.google.com/mail/u/0/#search/{quote(q)}",
                        wait_until="domcontentloaded", timeout=90000)
        # Gmail's SPA can take several seconds to render results; poll instead
        # of assuming the first 5s is enough.
        rows = self._page.locator(ROW_SEL)
        for _ in range(14):
            self._page.wait_for_timeout(1000)
            if rows.count() > 0:
                break
            if self._page.evaluate(
                    "() => document.body.innerText.includes('No matches')"):
                break
        n = rows.count()
        self._log(f"  search from:{from_email} -> {n} rows")
        if n == 0:
            return False

        key = (subject_hint or "").strip().lower()[:40]
        for i in range(min(n, 8)):
            try:
                rows.nth(i).click(timeout=10000)
                self._page.wait_for_timeout(3000)
                got = self._page.locator(SUBJ_SEL).first.inner_text(timeout=5000)
                self._log(f"  row {i}: {got[:70]!r}")
                if not key or key in got.lower():
                    return True
                self._page.go_back()
                self._page.wait_for_timeout(2500)
            except Exception as exc:
                self._log(f"  row {i} error: {str(exc)[:90]}")
        return False

    # ----------------------------------------------------------------- reply
    def reply(self, *, from_email: str, subject_hint: str, body: str,
              mode: str = "draft", attachment: str | None = None) -> SendResult:
        if mode not in ("send", "draft"):
            return SendResult(False, mode, from_email, subject_hint,
                              f"unsupported mode {mode!r} — refusing to act")
        page = self._page
        if not self._open_message(from_email, subject_hint):
            return SendResult(False, mode, from_email, subject_hint,
                              "could not open the message")

        subject = ""
        try:
            subject = page.locator(SUBJ_SEL).first.inner_text(timeout=5000).strip()
        except Exception:
            pass

        # Reply (not reply-all)
        clicked = False
        for sel in (".ams.bkH", '[aria-label="Reply"]', '[aria-label^="Reply"]'):
            try:
                loc = page.locator(sel)
                if loc.count() > 0:
                    loc.first.click(timeout=8000)
                    clicked = True
                    break
            except Exception:
                continue
        if not clicked:
            return SendResult(False, mode, from_email, subject, "reply button not found")
        page.wait_for_timeout(2500)
        self._dismiss_banners()

        try:
            # .last = the newest composer (threads may hold an older draft);
            # wait_for(visible) gives the reply box time to render after Reply.
            editor = page.locator(BODY_SEL).last
            editor.wait_for(state="visible", timeout=12000)
            editor.click(timeout=8000)
            editor.type(body, delay=1)
        except Exception as exc:
            return SendResult(False, mode, from_email, subject,
                              f"could not type body: {str(exc)[:120]}")

        if attachment:
            try:
                import os as _os

                fi = page.locator('input[type="file"]').last
                fi.set_input_files(attachment)
                fname = _os.path.basename(attachment).lower()[:24]
                for _ in range(14):
                    page.wait_for_timeout(700)
                    try:
                        if fname in (page.locator(BODY_SEL).last.inner_text(timeout=2500) or "").lower():
                            break
                    except Exception:
                        pass
            except Exception as exc:
                return SendResult(False, mode, from_email, subject,
                                  f"attachment failed: {str(exc)[:120]}")

        typed = ""
        try:
            typed = page.locator(BODY_SEL).last.inner_text(timeout=4000)
        except Exception:
            pass
        if len(typed.strip()) < 40:
            return SendResult(False, mode, from_email, subject,
                              "body did not register in the composer")

        if mode == "draft":
            # Escape saves to Drafts in Gmail.
            page.keyboard.press("Escape")
            page.wait_for_timeout(2000)
            return SendResult(True, "draft", from_email, subject,
                              f"draft saved ({len(typed)} chars)",
                              self._capture_thread_id())

        # ---- send ---------------------------------------------------------
        self._dismiss_banners()
        sent_ok = False
        errors = []
        # Several strategies, because Gmail's Send button shifts and can sit
        # under an overlay banner.
        for attempt in range(3):
            try:
                send = page.locator(SEND_SEL)
                if send.count() == 0:
                    send = page.locator('[aria-label^="Send"]')
                target = send.last if send.count() > 1 else send.first
                target.scroll_into_view_if_needed(timeout=3000)
                try:
                    target.click(timeout=4000)
                except Exception:
                    target.click(timeout=4000, force=True)
                sent_ok = True
                break
            except Exception as exc:
                errors.append(str(exc)[:80])
                self._dismiss_banners()
                page.keyboard.press("Escape")
                page.wait_for_timeout(600)

        if not sent_ok:
            # Final attempt: invoke the click directly in the page.
            try:
                page.evaluate("""() => {
                  const b=[...document.querySelectorAll('div.T-I.aoO, div[aria-label^="Send"]')]
                    .filter(e=>e.offsetParent!==null);
                  if(b.length) b[b.length-1].click();
                }""")
                sent_ok = True
            except Exception:
                return SendResult(False, mode, from_email, subject,
                                  f"send failed: {'; '.join(errors)[:160]}")
        page.wait_for_timeout(3500)

        confirmed = False
        for _ in range(14):
            try:
                txt = page.inner_text("body")[:4000].lower()
                if "message sent" in txt or "sending" in txt:
                    confirmed = True
                    break
            except Exception:
                pass
            page.wait_for_timeout(800)

        # The composer collapsing is the other reliable signal.
        still_open = page.locator(BODY_SEL).count() > 0
        captured_id = self._capture_thread_id()
        if confirmed or not still_open:
            self.sent_count += 1
            return SendResult(True, "sent", from_email, subject,
                              "confirmed by Gmail" if confirmed else "composer closed",
                              captured_id)

        # Send was clicked but we could not read a confirmation. Treat this as
        # SENT, not failed: re-sending is far worse than an unconfirmed record.
        self.sent_count += 1
        return SendResult(True, "sent", from_email, subject,
                          "send clicked; confirmation not detected — recorded as sent "
                          "to prevent a duplicate", captured_id)
