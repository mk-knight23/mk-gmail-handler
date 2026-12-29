# Operations Runbook

Everything an operator needs: check, run, pause, recover.

## Health check

```bash
./.venv/bin/python mk_gmail_handler.py check
```

Shows: account, mode, paused/stop-file flags, OAuth status, ledger path, DB counts.

## Daily commands

| Goal | Command |
|---|---|
| Full inbox sweep (all mail) | `./.venv/bin/python scripts/ops/browser_inbox.py --fresh --max 1700 --pages 44 --out data/inbox_sweep.json` |
| See what the hourly job would do | `./.venv/bin/python scripts/ops/hourly_scan.py --dry` |
| Send queued replies | `./.venv/bin/python mk_gmail_handler.py run --mode send` (guarded inbox workflow). `scripts/ops/send_pending_replies.py` is **disabled** (review-only, exits 2): its old hard-coded click path bypassed STOP/pause/mode/ledger |
| Record manual sends (avoid double-send) | `./.venv/bin/python scripts/ops/record_manual_sends.py` |
| Rebuild resume ATS text + manifest | `./.venv/bin/python scripts/setup/build_resume_library.py` |
| Create/refresh label filters | `./.venv/bin/python scripts/labels/make_label_filters.py` |

## The hourly job

`com.mkazi.recruitagent` → `scripts/ops/hourly_scan.py` every 3600 s, plus the
dashboard `com.mkazi.recruitagent.dashboard` on `:8787`.

```bash
./scripts/launchd.sh status
./scripts/launchd.sh install     # after editing deploy/*.plist
./scripts/launchd.sh uninstall
tail -f logs/hourly.out.log
```

## Emergency stop

```bash
./.venv/bin/python mk_gmail_handler.py pause      # operator pause (survives restarts)
touch STOP                                        # hard stop, checked per message
./.venv/bin/python mk_gmail_handler.py resume
rm STOP
```

## Modes

`draft` (default, writes Gmail drafts) → `send` (auto-send allowlisted categories only).

```bash
./.venv/bin/python mk_gmail_handler.py mode draft
./.venv/bin/python mk_gmail_handler.py mode send
```

## Gmail transport

The Gmail API is unauthenticated (deleted OAuth client). Mail therefore runs
through the **signed-in Chrome profile** over CDP on `127.0.0.1:9222`.

**Start Chrome only via:**

```bash
cd ~/.mk-autoapply-live && ./.venv/bin/python scripts/start_chrome.py
```

It passes `--use-mock-keychain`. Launching Chrome by hand without that flag
breaks token decryption and signs Gmail out. If Chrome crashes, clear stale
`SingletonLock`/`SingletonCookie`/`SingletonSocket` in
`~/.mk-autoapply-live/user_data/` before relaunching.

## Resolving an ambiguous send (`SEND_UNKNOWN`)

An ambiguous send (click happened, no provider id) is never retried automatically and blocks
that recipient via `send_intents`/`prior_attempt`. To resolve it from evidence you read in
Gmail's Sent folder:

```bash
# 1. list ambiguous intents
./.venv/bin/python mk_gmail_handler.py reconcile | jq '.pending_intents'

# 2. open Gmail -> Sent, find the message, copy its id (URL fragment / "Show original")
# 3. confirm it (no email is sent; writes the missing ledger row + history entry)
./.venv/bin/python mk_gmail_handler.py confirm-sent \
    --operation-id "<operation_id>" --gmail-message-id "<message_id>"
```

`confirm-sent` refuses anything that is not ambiguous, rejects malformed ids, moves the intent
to `SENT_CONFIRMED`, marks the decision `sent`, and inserts the `send_ledger` row if missing
(so cooldown/dedup see it). If the message is **not** in Sent, leave it — the recipient stays
blocked by design; use `mkgh reconcile --sent-json sent.json` for a bulk read-only comparison.

## Recovery

| Symptom | Fix |
|---|---|
| `ECONNREFUSED 127.0.0.1:9222` | Chrome is down → `start_chrome.py` |
| Gmail shows sign-in page | sign in once in that Chrome window |
| dashboard 404 / dead | `./scripts/launchd.sh install` and check `logs/dashboard.err.log` |
| hourly job not firing | `./scripts/launchd.sh status`, check `logs/hourly.err.log` |
| duplicate-send risk | run `record_manual_sends.py` after any manual reply |

## Logs

`logs/hourly.out.log` · `logs/dashboard.out.log` · `logs/notifications.log`
(old rotations archived under `logs/archive/`).

## Tests

```bash
./.venv/bin/python -m pytest -q        # 173 tests, no network, no real email
```

## Public website

The dashboard at `http://127.0.0.1:8787` is exposed publicly through a
cloudflared quick tunnel (launchd job `com.mkazi.recruitagent.tunnel`).

```bash
./scripts/launchd.sh status     # prints the current public URL
tail -f logs/tunnel.log         # tunnel log
```

Quick-tunnel URLs change whenever the tunnel restarts. For a stable hostname
attach a named tunnel to a Cloudflare account (needs `cloudflared login`).

### Local static report

`scripts/ops/build_site.py` writes a self-contained white/gold `site/index.html`
inside the canonical private repository. Refresh it with:

```bash
./scripts/ops/publish_site.sh
```

The existing `com.mkazi.recruitagent.site` launchd job refreshes this file
every 6 hours, copies it to `docs/index.html`, commits and pushes to `main`.
GitHub Pages serves `main:/docs` at https://mk-knight23.github.io/mk-gmail-handler/.
Logs: `logs/site.out.log`.

For cutover, update the local main checkout, run the command above, verify
the report, and confirm no legacy publisher is running. Then unpublish the
old report's GitHub Pages site and archive or delete its repository after
preserving any needed history. Public hosting is not enabled by this change;
never publish private correspondence or change the main repo's visibility.
