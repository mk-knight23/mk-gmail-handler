# Product Boundaries — MK AutoApply vs MK Gmail Handler

These two are **separate products, not modules of one app**. They maintain
separate repositories, configs, databases, logs, schedulers, tests and
dashboards. Never merge them; never implement the other product's job.

## The split

| | MK AutoApply (Product 01) | MK Gmail Handler (Product 02) |
|---|---|---|
| When | before / during application | after application |
| Does | job discovery, portal + ATS integration, form filling, screening answers, resume selection for the form, submission, submission evidence | Gmail monitoring, full-email retrieval, classification, human-vs-automated sender, labels, application matching, recruiter replies, email screening answers, resume selection in emails, follow-ups, interview scheduling, assessment deadlines, offer/rejection detection, approval requests, communication analytics |
| Ledger | **owns** the application ledger | **read-only** copy + sync |

## Must NOT build (in Gmail Handler)

- job discovery · job-portal scraping · ATS application drivers
- application form filling · application workers/queues · submission
- job suitability scoring · resume **generation** · profile builders
- cold-email marketing systems

## Must NOT build (in AutoApply)

- Gmail integration · email classification · recruiter email replies
- email follow-ups · calendar scheduling · interview management
- offer management · email analytics · profile/resume generation
- job suitability scoring · subjective job ranking

AutoApply may consume a separately approved **evidence export** from Gmail
Handler in future, but never shares a writable database.

## Shared facts — one source of truth

Candidate profile, approved answer bank, resume library, portfolio links and
verified experience are shared. **Neither product invents facts or silently
overwrites shared candidate information.**

This repo keeps a one-way vendored copy in `knowledge/`, re-synced from
AutoApply by `scripts/setup/sync_knowledge.py`. AutoApply is the origin of the
shared facts; Gmail Handler never writes back.

## Integration (as implemented here)

- `config.yaml` `paths.ledger` → `/Users/mkazi/.mk-autoapply-live/applications.csv`
  (read-only). `hourly_scan` calls `matching.import_ledger()` each run —
  idempotent, read-only, sync only.
- Gmail Handler owns its own SQLite DB, its own launchd jobs
  (`com.mkazi.recruitagent`, `.dashboard`, `.tunnel`, `.site`), its own logs,
  its own GitHub repo and its own report site.
- No shared writable database. No direct writes to the other product's repo.

## Independent operation

AutoApply keeps running if Gmail Handler is down, and vice versa. Starting,
stopping or updating one product must not affect the other.

**Shared infrastructure to be careful with:** the Gmail browser transport
connects over CDP to `127.0.0.1:9222` on the Chrome profile owned by AutoApply
(`/Users/mkazi/mk-autoapply/user_data`). Rules for that:

- Open and close **only our own tab**.
- **Never kill/pkill/restart the shared Chrome** or its profile — that is
  AutoApply's browser session too. If Chrome is down, coordinate first.
- Launch Chrome only via `mk-autoapply/scripts/start_chrome.py` (it passes
  `--use-mock-keychain`; without it the profile's Google tokens fail to decrypt).

## When a request belongs to the other product

Document the requirement and stop — do not implement it in the wrong repo.
Do not start a third product without explicit approval.

## Success metrics

- **AutoApply**: confirmed applications, throughput, form completion rate,
  answer-bank coverage, platform reliability, technical failure reduction.
- **Gmail Handler**: classification accuracy, reply quality, response time,
  application matching, interview coordination, missed-opportunity reduction.
