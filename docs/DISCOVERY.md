# Phase 1 — Environment Discovery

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
| Project Python | `/Users/mkazi/mk-recruitment-agent/.venv` (3.14.7) |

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
