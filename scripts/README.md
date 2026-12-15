# Scripts

All scripts run with the project venv:

```bash
./.venv/bin/python scripts/<group>/<name>.py
```

## ops/ — used in normal operation

| Script | Purpose |
|---|---|
| `ops/hourly_scan.py` | the scheduled job: scan → classify → match → reply (`--dry`, `--mode`) |
| `ops/browser_inbox.py` | full Gmail inbox sweep over CDP (`--fresh --max N --pages N --out`) |
| `ops/reply_batch.py` | send a batch of prepared replies |
| `ops/send_pending_replies.py` | send the queued courtesy/interest replies |
| `ops/record_manual_sends.py` | record hand-sent replies in `send_ledger` (duplicate guard) |

## labels/ — mailbox sorting

| Script | Purpose |
|---|---|
| `labels/make_label_filters.py` | create the Recruit/* Gmail filters with backfill |
| `labels/../legacy/bulk_label.py` | superseded bulk-labelling attempt (kept for reference) |

## setup/ — one-off setup

| Script | Purpose |
|---|---|
| `setup/build_resume_library.py` | extract ATS text + manifest from the resume PDFs |

## analysis/ — read-only reporting

| Script | Purpose |
|---|---|
| `analysis/analyze_inbox.py` | category breakdown of the last sweep |
| `analysis/categorize_inbox.py` | tag an inbox snapshot |
| `analysis/build_report.py` | build the HTML/CSV recruitment report |

## legacy/ — one-off, kept for history

`wellfound_reply.py`, `ziprecruiter_reply.py`, `bulk_label.py`, `create_filters.py`.
They worked in their moment; the general path supersedes them.

## scripts/launchd.sh

```bash
./scripts/launchd.sh install|uninstall|status|restart
```

Installs the hourly scanner and the dashboard from `deploy/*.plist`.

## scripts/security_check.sh

Secret scan + permission check + git-history check. Also the pre-commit hook.
