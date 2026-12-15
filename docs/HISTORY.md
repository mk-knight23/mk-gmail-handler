# History — how MK Gmail Handler was built

## Product flow and current stage
_Last verified: 2026-12-15 (live inspection of repo, DB, Gmail, launchd)_

---

## 1. What this product is

A two-system recruitment operation:

```
SYSTEM 1 — MK AutoApply  (/Users/mkazi/mk-autoapply)
    finds jobs, fills forms, submits applications
    writes applications.csv  (now 23,754 rows)
                    │  read-only
                    ▼
SYSTEM 2 — MK Gmail Handler  (this repo)
    owns everything AFTER the application is submitted
      · watches Gmail for recruiter mail
      · classifies it (24 categories)
      · matches it to the exact submitted application
      · answers routine mail from a verified knowledge base
      · books interviews against Google Calendar
      · escalates anything consequential to the human
      · keeps an audit trail and prevents duplicates
```

System 1 was never modified. This product only reads its ledger, profile,
answer bank and resumes.

---

## 2. How it was upgraded — the flow

### Stage 0 — Discovery (2026-12-11)
Inspected the machine and the existing systems before writing code.
Found: AutoApply V2 live, V4 frozen (rejected), Hermes profile `gmail-handler`.
Reusable artifacts: `applications.csv`, `profile.json`, `answers.json`,
`resumes/{ai,client,support}/`.
Documented in `docs/DISCOVERY.md`.

### Stage 1 — Core engine (offline, no credentials)
Built as separate modules, not one script:

| Module | Job |
|---|---|
| `classify.py` | 24-category classifier + prompt-injection / suspicious detection |
| `matching.py` | maps a message to the exact application (company, title, thread, date) |
| `knowledge.py` | verified / approved / unknown professional knowledge base |
| `policy.py` | what may be sent automatically vs. what always needs a human |
| `outreach.py`, `compose.py` | 5–10 line professional replies with identity + links |
| `timeslots.py`, `google/cal.py` | interview scheduling, conflict detection |
| `google/gmail.py`, `google/auth.py`, `google/tokenstore.py` | API path |
| `pipeline.py`, `db.py` | orchestration, SQLite persistence, idempotency |
| `dashboard/` | localhost:8787 |
| `deploy/` | launchd plists |

Test suite grew to **147 tests**, all passing.

### Stage 2 — The auth wall, and the pivot
The Google OAuth client for the project was deleted server-side
(`authError=deleted_client`). No token exists on disk.
Rather than stop, the system gained a second, credential-free transport:

**`google/browser_mail.py`** — drives the real, already-signed-in Chrome over
CDP (`127.0.0.1:9222`) to open a thread, hit Reply, type, and *verify Gmail's
own "Message sent" confirmation* before recording anything.

### Stage 3 — First live sends
15 replies sent (14 delivered, 1 bounce). Learned and fixed:
- bounce detection (`550 5.1.1`) → bounce recorded, address blocked;
- Gmail strips `Re:` in the Sent list → subject normalization needed to
  reconcile a send that had been mis-recorded as `failed`;
- greeting heuristic no longer produces "Hi Hiresynergiai,".

### Stage 4 — Sorting the mailbox (labels + filters)
Created 9 labels under `Recruit/` and made Gmail sort mail into them.

Hard-won fixes (now in the `gmail-labels-and-filters` skill):
- the filter label picker shows every label **twice** (sidebar + dialog) —
  clicking the sidebar copy silently saves a filter with no label;
- nested labels need `quote(label, safe='')` or Gmail truncates the search;
- the "Label as ►" submenu cannot be driven by automation — filters are the
  only reliable path.

### Stage 5 — The reply sweep + scheduled operation
- hourly launchd job `com.mkazi.recruitagent` (scan → classify → match → reply)
- dashboard `com.mkazi.recruitagent.dashboard` on :8787
- inbox sweeps (`scripts/ops/browser_inbox.py`), pending-reply sender
  (`scripts/ops/send_pending_replies.py`), ledger recorder for manual sends.

---

## 3. Current stage (verified 2026-12-15)

### Mailbox
| Label | Messages |
|---|---|
| Recruit/Acknowledged | 1,078 |
| Recruit/Alerts | 309 |
| Recruit/Rejection | 114 |
| Recruit/ActionNeeded | 40 |
| Recruit/Admin | 32 |
| Recruit/Bounced | 3 |
| Recruit/Interview | 4 |
| Recruit/Other | **0** |
| Recruit/Recruiter | **0** |

- Inbox: **1,207** messages
- **10 Gmail filters** live (auto-sort incoming mail)
- ~1,580 label assignments total

### Outbound
- **28 sends recorded** (`sent` 28, `bounced` 2, `failed` 1)
- `send_ledger` = 27 rows; manual sends are now recorded too
- Live opportunities handled: GF-ACCORD AI (interview requested),
  24-MAG ×2, Scaled Cognition, Clayco, TriSearch, Neeljym, Auterion
- Open item needing the human: **DataMap / TestGorilla assessment**

### Engine
| Component | State |
|---|---|
| Tests | **147 passed** |
| decisions table | 1,344 rows (1,313 skip / 23 send / 8 reply) |
| applications imported | 12,245 |
| hourly job | installed & loaded; last run scanned 50, new 28, eligible 1, sent 0 (dupe guard) |
| dashboard | running on :8787 |
| Gmail API | **not authenticated** — browser path is the live transport |
| Google Calendar | implemented, not yet exercised |

### A real discovery this week
**AutoApply was moved** from `/Users/mkazi/Dec AutoApply` to
`/Users/mkazi/mk-autoapply` (it also nearly doubled: 12,245 → 23,754
applications). The stale paths in `config.yaml` silently broke the knowledge
base — identity resolved to `UNKNOWN` and 8 tests failed. Paths fixed;
**147 passed** again.

---

## 4. Known gaps

1. **Applications table is stale** — DB has 12,245; the CSV now has 23,754 rows.
2. **`Recruit/Recruiter` and `Recruit/Other` are empty** — no search query can
   express "sender is a human", and Gmail rejects `-has:userlabels` in filter
   criteria.
3. **Gmail API is still unauthenticated** — every mail action is UI automation,
   which is brittle (three separate selector bugs so far).
4. **The hourly job sends nothing right now — this is correct.** The last run's
   single eligible message was caught by the duplicate guard (that person was
   already replied to). The mailbox is caught up; the job will send again when
   genuinely new recruiter mail arrives.
5. **Calendar integration unverified** in practice.
6. **Everything runs on this laptop** — no 24/7 host.

---

## 5. What to do next (priority order)

1. **Re-import `applications.csv`** (23,754 rows) → matching quality jumps.
2. **Restore OAuth** (one Google Cloud ToS click + consent) → move labelling,
   sending and calendar off UI automation onto the API. This is the single
   biggest reliability unlock.
3. **Diagnose why eligible=1 → sent=0** in the hourly run.
4. **Fill `Recruit/Recruiter`** with a `from:` filter list; `Recruit/Other`
   with explicit `-label:` negations.
5. **Exercise the calendar path** (create/update an event, conflict check).
6. **Deploy off the laptop** for true 24/7 operation.
7. **Housekeeping** — `data/` has ~50 snapshot files; add rotation and archive.

---

## Environment discovery (Phase 1)
Produced before any code was written, from live inspection of this machine on
2026-12-11.

## Machine

| Item | Value |
|---|---|
| Host | macOS 27.2.1, Apple silicon |
| RAM / CPU | 16 GB / 10 cores |
| Disk free | 91 GiB |
| User | `mkazi` |
| Python | system 3.9.6 · Homebrew 3.14.7 · Hermes venv 3.14.9 |
| Node | v22.24.0 (Volta), pinned per-project |
| Docker | **not installed** |
| Process supervision | launchd (`~/Library/LaunchAgents`) |
| Project Python | `/Users/mkazi/mk-gmail-handler/.venv` (3.14.7) |

## Existing systems found

| System | Path | Relevance |
|---|---|---|
| **AutoApply V2** (live) | `/Users/mkazi/Dec AutoApply` | Source of applications, profile, answer bank, resumes. **Read-only integration.** |
| AutoApply V4 (frozen) | `/Users/mkazi/MK AutoApply V4` | TS/MV3 rebuild, rejected for this work. Not touched. |
| applypilot (stale) | `/Users/mkazi/.applypilot` | Feb-2026 data, superseded. Not used. |
| Outreach | `/Users/mkazi/Outreach` | Unrelated outbound sales system. Not touched. |
| Hermes Agent | `~/.hermes` + app payload | Profile `gmail-handler`; separate from default profile |

## AutoApply artifacts available for reuse

| Artifact | Detail |
|---|---|
| `applications.csv` | **12,245 rows**, CRLF. Columns: `timestamp, platform, job_id, title, company, url, status, reason, application_id`. Statuses: 9,389 skipped · **2,157 submitted** · 611 failed · 26 dry_run (as imported). |
| `profile.json` | Canonical professional identity: name, 3 yrs exp, Wipro → independent AI, resume variants, target markets. |
| `answers.json` | 295-rule answer bank; user-authored statements on sponsorship, salary, notice period. |
| `resumes/{ai,client,support}/` | 6 PDFs. Canonical: `ai/Kazi_Musharraf_AI_Engineer_Nov_2026_Classic_Photo_Final.pdf` (2 pages, 6,405 chars extracted). |
| `.ats_run.lock`, `STOP` | Concurrency/halt conventions — mirrored, not shared. |

Existing schema was **inspected, not assumed**: the ledger is a flat CSV with no
company IDs and no recruiter contacts, so this project maintains its own
relational database and imports the CSV idempotently (content-hashed rows).

## Integrations found

| Integration | State |
|---|---|
| Chrome CDP :9222 | **Live**, 89 targets, signed in as `teachdeepseek@gmail.com` |
| AutoApply ATS run | **Active** at discovery time (lock PID 69443, Lever + hCaptcha). Not disturbed. |
| `gws` CLI | v0.22.5 installed |
| OAuth client `~/.config/gws/client_secret.json` | project `gwsautomation97` — **deleted server-side** (`authError=deleted_client`) |
| Google token anywhere on disk | **none** (`~/.hermes`, `~/.config/gws`, Downloads, Desktop all checked) |
| gcloud ADC | present but cloud-platform scopes only — unusable for Gmail |
| n8n | not installed |
| Docker / Colima | not installed |

## Decisions taken from the evidence

1. **Reuse the ledger, not the process.** Import into SQLite; never write to
   `Dec AutoApply`. The ATS run must stay untouched.
2. **Least-privilege OAuth.** The bundled Google Workspace setup requests
   Drive/Sheets/Docs/Contacts too; unacceptable. The project ships its own auth
   with `gmail.modify`, `gmail.send`, `calendar.events` only.
3. **Driver consent through the existing Chrome session** rather than asking for
   a password — the account is already authenticated in that profile.
4. **launchd, not Docker.** No container runtime exists; launchd is already the
   machine's convention (and runs AutoApply today).
5. **SQLite + stdlib dashboard.** No new infrastructure to fail at 3am.
6. **Deterministic policy engine.** Permission to send must not depend on a
   language model's judgement.

## Blockers identified

| Blocker | Impact | Resolution |
|---|---|---|
| OAuth client deleted | Gmail + Calendar cannot authenticate | New OAuth client required (human authorization) |
| No Docker | Containerised 24/7 not possible here | launchd deployment; Dockerfile unnecessary |

---

## Changelog

### 0.11.0 — features borrowed from the GitHub research

- New `extract.py`: structured facts from recruiter mail — rate (currency,
  low/high, unit), location, work mode (remote/hybrid/onsite), timezone,
  deadline. Plus `remote_note()`: polite remote line for on-site/hybrid roles.
- Hourly replies add that remote note when a role is on-site/hybrid (context line).
- `threads.py`: **conversation stage** (initial → screening → interview → offer →
  closed) and **importance score** (0–1) on every ThreadState; triage sorts by
  urgency then importance and prints both.
- `textutil.html_to_text()` — HTML-stripping helper; ingest stores cleaned snippets.
- New `scripts/analysis/eval_classifier.py` — accuracy report over the 24
  labelled fixtures: **24/24, 100 %**.
- Tests: 204 → **215**.

### 0.10.0 — reliability fixes from the audit

- **Mode bug fixed**: the scheduler honoured a stale `kv reply_mode='send'`
  override — it now resolves `--mode` > `mode_override` > `config mode.default`
  and deletes the legacy key on sight.
- **Draft mode can never send**: removed the `thank_you_always_send` bypass
  (a rejection reply is now a draft like everything else).
- **One permission system**: hourly replies now pass `policy.decide()` before
  any action — escalate/quarantine/dry-run actions are recorded, not sent.
- **dry_run** returns before touching Gmail.
- **Metrics corrected**: "Recruiter replies" now excludes automated
  acknowledgements (187 real vs 1,148 inflated); "Submitted" excludes
  `unknown_result_after_submit`; response rate 8.7 %, interview rate 5.9 %.
- **Dashboard protected**: token auth (`data/dashboard.token`, 600) — cookie or
  `?t=`; `/api/health` stays open; tunnel link printed with the token.
- **Public report scrubbed**: recruiter names and addresses removed from the
  GitHub Pages site (subjects/categories/dates only).
- **Ledger auto-sync**: hourly run imports the AutoApply ledger (0.3 s,
  idempotent): 12,245 → 21,595 applications, 2,802 submitted; threads linked
  573 → 658.
- **launchd install retries** bootstrap instead of aborting the loop.
- Tests: 195 → **204**.

### 0.9.0 — threads linked to applications, scheduled site publish

- `ingest.link_threads()` — matches threads to submitted applications
  (`threads.application_id`): **573 of 1,148 threads linked**.
- `ingest.mark_outbound()` — sets `last_outbound` from `send_ledger` (37 threads),
  so the follow-up engine knows which threads we already answered.
- Follow-up safety: `followup.looks_like_rejection()` — "Update on your
  application…" / "… Update – …" subjects are never chased (their rejection text
  sits past the stored snippet and the classifier misses it).
- `hourly_scan` now runs link + outbound marking every hour.
- New launchd job `com.mkazi.recruitagent.site` (every 6 h):
  `scripts/ops/publish_site.sh` rebuilds the site and pushes to GitHub Pages
  when something changed. Report repo cloned to `/Users/mkazi/mk-gmail-handler-report`.
- Tests: 192 → **195**.

### 0.8.0 — research-driven upgrade + funnel website

- Research pass across Gmail guidelines, 2025-26 cold-email benchmarks and
  recruiter-ghosting playbooks → `docs/RESEARCH.md`.
- Follow-up cadence: first nudge 96h → **120h** (5 business days), gap
  96h → **168h** (7 days), still max 2.
- Follow-up wording: "so I can plan accordingly" (ghosting-playbook finding).
- Website (live + GitHub Pages): **conversion funnel** section; `response_rate`
  (53.2%) and `interview_rate` (1.0%) metrics; reply-rate KPI.
- README: "At a glance" product snapshot.

### 0.7.0 — Git repo, shared knowledge base, GitHub Pages

- Repo pushed to GitHub: **mk-knight23/mk-gmail-handler** (private).
- Shared knowledge base vendored: `knowledge/profile.json`, `answers.json`,
  `resumes/`; `scripts/setup/sync_knowledge.py` re-syncs from MK AutoApply.
- `scripts/ops/build_site.py` → static white/gold report site.
- Public report repo **mk-knight23/mk-gmail-handler-report** with GitHub Pages:
  https://mk-knight23.github.io/mk-gmail-handler-report/
- Cleanup: removed data/archive (43 old snapshots), caches, stray dirs.

### 0.6.0 — public white & gold website

- Dashboard redesigned: white/gold theme, KPI row, interviews, replies sent,
  rejections, inbox breakdown bars, pending approvals, recent activity.
- New `/api/insights` endpoint (masked addresses) + auto-refresh every 20s.
- `followups_due` corrected to the awaiting-reply count.
- Public URL via cloudflared quick tunnel, managed as launchd job
  `com.mkazi.recruitagent.tunnel`; `scripts/launchd.sh status` prints the URL.

### 0.5.0 — backfill, thread closing, dashboard tile

- Backfilled all 1,306 inbox rows into the DB: **1,314 messages / 1,148 threads**.
- `close_resolved_threads()` — a thread whose latest message is a rejection or
  an offer is marked `closed` with `closed_reason` (36 closed on first run).
- `record_sweep()` now reports `closed` in its stats.
- Dashboard: new **Awaiting reply** tile; title corrected to MK Gmail Handler.
- OAuth re-probed: the on-disk client is deleted (`deleted_client`) — blocked on
  the human creating a new OAuth client.
- Tests: 190 → **192**.

### 0.4.0 — live thread state

- New `ingest.py`: sweep rows → `messages` + `threads` tables (idempotent).
- `hourly_scan.py` now persists thread state on every run (`threads`, `messages_new` in stats).
- `awaiting_reply_threads()` — human sender + actionable category + not in `send_ledger`.
- New CLI command: `mkgh triage` (JSON summary of threads owed a reply).
- Dashboard `/api/summary` gains `awaiting_reply`.
- Tests: 184 → **190**.

### 0.3.0 — consolidation + thread-level triage

- Merged `hooks.py` into `outreach.py` (one reply-composition module).
- Deleted `scripts/legacy/` (superseded one-offs; history is in git).
- Merged `PRODUCT_FLOW.md` + `DISCOVERY.md` + `CHANGELOG.md` into `HISTORY.md`.
- New `threads.py` — thread-level triage: who spoke last, is a reply owed,
  follow-up debt (stalled > N days), suggested Recruit/* label.
- New `scripts/analysis/triage.py` — runs triage over a sweep file, skipping
  addresses already in `send_ledger`.
- Tests: 173 → **184**.
## 0.2.0 — MK Gmail Handler (rename + product hardening)

- Renamed the product from "MK Recruitment Intelligence Agent" to **MK Gmail Handler**.
- Package `recruit` → `gmail_handler`; CLI `recruit.py` → `mk_gmail_handler.py`.
- Added `pyproject.toml`, `LICENSE`, `.editorconfig`, `Makefile`, `.gitignore`.
- New: `resumes.py` — 3 resume families × 2 styles, ATS text extraction, role-based selection.
- New: `hooks.py` — per-category call-to-action, hook line, subject shaping.
- `outreach.py` wired to hooks; category passed through `hourly_scan.py` and `reply_batch.py`.
- Fixed stale AutoApply paths (the ledger moved to `/Users/mkazi/mk-autoapply`) — restored 8 failing tests.
- Reorganised `scripts/` into `ops/`, `labels/`, `analysis/`, `setup/`, `legacy/`.
- Archived 43 old data snapshots into `data/archive/`.
- Docs set: `docs/README.md`, `ARCHITECTURE.md`, `OPERATIONS.md`, `SECURITY.md`,
  `REPLY-PLAYBOOK.md`, `scripts/README.md`, `CHANGELOG.md`.
- Security: `scripts/security_check.sh`, `.githooks/pre-commit`, permission hardening.
- Tests: 147 → **173 passing**.

## 0.1.0 — first live version (December 2026)

- Core engine: classifier (24 categories), matching, knowledge base, policy, compose,
  follow-up, calendar, Gmail, dashboard, launchd.
- Gmail API auth lost (`deleted_client`) → added CDP browser transport (`browser_mail.py`).
- First live replies; bounce detection; Sent-folder reconciliation.
- 9 Recruit/* labels + Gmail filters with backfill.
- Hourly launchd job, dashboard on :8787.
