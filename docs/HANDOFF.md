# MK Gmail Handler — Complete Handoff

_State as of 2026-12-15._

## 1. One paragraph

**MK Gmail Handler** is an autonomous recruitment-email agent for the Gmail
account `teachdeepseek@gmail.com`. It watches the inbox hourly, classifies every
message into 24 recruitment categories, matches it to the exact job application
in the companion **MK AutoApply** ledger, sorts mail into Gmail labels, replies
to human recruiters in the owner's own voice (5–10 lines, hook + concrete CTA +
links, right resume attached, answers from a verified knowledge base), schedules
interviews, and escalates anything consequential (salary, offers, unknown facts,
suspicious mail) to the human instead of answering. It has a live white/gold
dashboard and a public GitHub Pages report.

## 2. The two-product system

```
MK AutoApply  (/Users/mkazi/mk-autoapply)  — finds jobs, fills forms, submits
     │  writes applications.csv (23,754 rows; 2,157 submitted)
     │  also holds profile.json, answers.json, resumes/
     ▼  read-only
MK Gmail Handler (/Users/mkazi/mk-gmail-handler) — owns everything AFTER applying
     ├─ knows the candidate (vendored knowledge base)
     ├─ reads Gmail, classifies, sorts, matches to applications
     ├─ writes and sends replies
     ├─ books interviews against Google Calendar (implemented, unexercised)
     └─ escalates decisions to the human
```

The two products share a knowledge base. Gmail Handler keeps a vendored copy in
`knowledge/` (profile.json, answers.json, 6 resume PDFs) synced by
`scripts/setup/sync_knowledge.py`; the application ledger is read live, read-only,
from AutoApply.

## 3. What it does (the pipeline)

1. **Scrape** — hourly job reads the inbox (browser automation over CDP today).
2. **Ingest** — `ingest.record_sweep()` persists rows into `messages` + `threads`
   (idempotent message IDs), `close_resolved_threads()` closes rejection/offer
   threads, `link_threads()` matches threads to applications (573 linked),
   `mark_outbound()` sets `last_outbound` from `send_ledger`.
3. **Classify** — `classify.py`: 24 categories + prompt-injection & fraud detection.
4. **Match** — `matching.py`: message → exact submitted application.
5. **Triage** — `threads.py`: who spoke last, is a reply owed, follow-up debt.
6. **Decide** — `policy.py`: send / draft / escalate / skip. Deterministic code
   is the only thing that can authorise a send.
7. **Compose** — `outreach.py` (incl. hooks): greeting, 3 lines on what he does,
   one hook about their company/role, links, per-category CTA, sign-off.
8. **Attach** — `resumes.select(role)` picks an ATS-safe resume variant.
9. **Send** — `google/browser_mail.py` over CDP (or `google/gmail.py` API when
   authorised); verifies Gmail's own "Message sent" confirmation.
10. **Record** — `send_ledger` + `audit_log`; idempotency keys prevent double sends.

## 4. Repository

GitHub (private): https://github.com/mk-knight23/mk-gmail-handler
Local: `/Users/mkazi/mk-gmail-handler` (git repo, 11 commits)

```
mk_gmail_handler.py         CLI entry (python mk_gmail_handler.py <cmd>)
pyproject.toml              mk-gmail-handler 0.2.0
config.yaml                 account, paths, modes, caps, calendar, followup
knowledge/                  profile.json, answers.json, resumes/ (vendored)
src/gmail_handler/
  classify.py matching.py knowledge.py resumes.py threads.py ingest.py
  outreach.py compose.py policy.py reply_targeting.py timeslots.py followup.py
  pipeline.py db.py config.py notify.py simulate.py cli.py
  google/ auth.py tokenstore.py gmail.py browser_mail.py cal.py
  dashboard/app.py + static/index.html
scripts/
  ops/       hourly_scan.py browser_inbox.py reply_batch.py
             send_pending_replies.py record_manual_sends.py build_site.py
             publish_site.sh
  labels/    make_label_filters.py
  analysis/  analyze_inbox.py categorize_inbox.py build_report.py triage.py
  setup/     build_resume_library.py sync_knowledge.py
  launchd.sh security_check.sh
tests/       195 tests (no network, no real email)
deploy/      4 launchd plists
site/        local static report (built inside this repository)
docs/        README( index) ARCHITECTURE OPERATIONS SECURITY REPLY-PLAYBOOK
             RESEARCH HISTORY CHANGELOG(in HISTORY) HANDOFF(this file)
```

## 5. Live numbers (2026-12-15)

| Metric | Value |
|---|---|
| Applications in DB (from ledger) | 12,245 (2,157 submitted) |
| Messages ingested | 1,314 |
| Threads | 1,148 (573 linked to applications) |
| Reply rate (responses ÷ submitted) | 53.2 % |
| Interview invitations | 11 (rate 1.0 % of replies) |
| Replies sent by the agent | 27 |
| Rejections received | 37 |
| Awaiting reply | 0 |
| Tests | 195 passing |

## 6. Reply system

- Voice: positive, professional, concise, confident, never desperate.
- 5–10 non-empty lines; enforced by tests.
- **Hook**: verified company note when we have one (`COMPANY_NOTES`), else a
  role-based line; never invents company facts.
- **CTA by category** (`outreach.py`): interview invite → "send the slot and I'll
  confirm"; scheduling → "send two or three windows"; resume request → attached
  + offer variant; rejection → gracious close; assessment → "I'll complete it".
- **Time zone**: IST (UTC+5:30) stated for scheduling.
- **Links**: exactly 3 (portfolio mkazi.live · GitHub mk-knight23 · LinkedIn) —
  kept at the deliverability cap.
- **Subjects**: thread-correct `Re: <original>`, truncated to 60 chars.
- **Follow-ups** (`followup.py`): max 2; first after 120 h (5 business days),
  7 days between; never on rejection/offer/suspicious; never when we owe a reply;
  `looks_like_rejection()` guards against "Update on your application…" subjects
  whose rejection text sits past the stored snippet.

## 7. Knowledge base

- `knowledge/profile.json`: identity, links, 3 yrs exp, Wipro, degree, certs.
- `knowledge/answers.json`: 496-rule answer bank (user-authored).
- `knowledge/resumes/{ai,client,support}/`: 6 PDFs — families × classic (ATS) / visual.
- Provenance: VERIFIED / APPROVED / UNKNOWN. Unknown is never turned into a fact;
  the reply is withheld and escalated.

## 8. Safety rules (all enforced in code + tests)

- Deduplication: idempotency keys, `already_replied`, `-in:sent -in:drafts`.
- Rate caps: 12/hour, 40/day, 3/thread.
- Confidence gate: below 0.72 → draft, never send.
- Sensitive categories (salary, offer, unknown info, suspicious) escalate in every mode.
- Robots (`no-reply@`, ATS domains) never get replies; bounces are blocked.
- Inbound mail is untrusted; prompt-injection patterns force escalation.
- No offer is accepted/negotiated/signed by the agent.

## 9. Automation & hosting

- 4 launchd jobs: `com.mkazi.recruitagent` (hourly scan), `.dashboard` (:8787),
  `.tunnel` (cloudflared → public URL), `.site` (refresh local report every 6 h).
- Live dashboard: `http://127.0.0.1:8787` + public tunnel URL
  (`./scripts/launchd.sh status` prints current; quick-tunnel URL rotates on restart).
- Static report: `site/index.html`, generated locally in the private product repository.
- The former separate report repository is legacy; stop publishing to it and retire it after local verification.
- Dashboard pages: KPI cards, conversion funnel, interviews table, replies sent,
  rejections, inbox breakdown bars, pending approvals, recent activity; 20 s auto-refresh.
- Gmail labels: 9 under `Recruit/` (Interview, Rejection, ActionNeeded, Recruiter,
  Acknowledged, Alerts, Admin, Bounced, Other) + 10 Gmail filters with backfill.

## 10. Evolution

- **0.1** core engine (classifier, matching, KB, policy, compose, follow-up,
  calendar, Gmail API path, dashboard, launchd) — 147 tests.
- **0.2** renamed to MK Gmail Handler, package `gmail_handler`, CLI
  `mk_gmail_handler.py`, resumes library, reply hooks, 173 tests; fixed stale
  AutoApply paths (project moved → restored 8 failing tests).
- **0.3** consolidation + `threads.py` triage (reply owed / debt / suggested label), 184 tests.
- **0.4** `ingest.py` → messages/threads tables live; `mkgh triage`; dashboard
  `awaiting_reply`; 190 tests.
- **0.5** backfill 1,306 rows → 1,314 messages/1,148 threads; `close_resolved_threads`;
  dashboard awaiting-reply tile; 192 tests.
- **0.6** white/gold public website; `/api/insights`; cloudflared tunnel launchd job.
- **0.7** GitHub private repo, shared knowledge base vendored, static report site
  on GitHub Pages; cleanup of old snapshots.
- **0.8** research-driven upgrade: follow-up cadence 120 h/168 h; ghosting
  wording; funnel + response/interview rates; `docs/RESEARCH.md`.
- **0.9** threads linked to applications (573), `mark_outbound`, rejection guard
  in follow-ups, scheduled Pages publish; 195 tests.

## 11. Known limitations / blockers

1. **Gmail API unauthenticated** — the on-disk OAuth client is deleted
   (`deleted_client`). Everything runs through browser automation (CDP on
   `127.0.0.1:9222`), which is brittle and needs Chrome running with the profile
   `/Users/mkazi/mk-autoapply/user_data` (launch only via
   `mk-autoapply/scripts/start_chrome.py`, which passes `--use-mock-keychain`;
   without it the profile's tokens fail to decrypt).
2. **Tunnel URL rotates** on restart (cloudflared quick tunnel); a stable
   hostname needs a named Cloudflare tunnel + `cloudflared login`.
3. **Google Calendar integration implemented but never exercised** (needs OAuth).
4. **Gmail labels Recruit/Recruiter and Recruit/Other are empty** — sending
   "human sender" can't be expressed as a Gmail filter query.
5. **Snippet truncation** (~200 chars) means the classifier misses some
   rejections; mitigated by the follow-up rejection guard but not for labels.
6. **`threads.status` stays open** for non-rejection threads (no close logic for
   silence/expired).
7. **Follow-ups not yet sending** — engine wired but `followups_due` currently 0
   (replies are recent); first real run will be after 120 h.
8. **GitHub Pages snapshot** updates every 6 h via launchd job (works only while
   the Mac is on).
9. Runs on one laptop; no 24/7 server.
10. AutoApply ledger in DB is stale-ish: 12,245 imported (CSV now ~23,754 lines);
    re-import would sharpen matching.

## 12. Recommended next steps (priority order)

1. **Restore OAuth** — create a new Google Cloud OAuth client; then
   `mkgh authorize --client-secret <file>`. Unlocks API transport, calendar, push
   notifications (`historyId` cursors) and retires CDP automation.
2. **Re-import the AutoApply ledger** (`mkgh import-ledger`) → better matching.
3. **Close idle threads** (no reply after N days → status closed) so triage and
   follow-ups stay accurate.
4. **Exercise calendar booking** end-to-end once OAuth exists.
5. **Full-body fetch for human threads** so rejection/ack classification isn't
   limited by snippet length.
6. **Stable public URL** via named Cloudflare tunnel (`status.mkazi.live`).
7. **Deploy off the laptop** (small Linux VM; the same code runs under
   systemd/cron; only launchd plists and Keychain storage are macOS-specific).
8. **Fill Recruit/Recruiter + Recruit/Other** labels via API once available.

## 13. How to operate

```bash
cd /Users/mkazi/mk-gmail-handler
./.venv/bin/python mk_gmail_handler.py check        # readiness report
./.venv/bin/python mk_gmail_handler.py triage       # threads + awaiting reply (JSON)
./.venv/bin/python mk_gmail_handler.py status       # totals
./.venv/bin/python mk_gmail_handler.py simulate     # offline full run
./.venv/bin/python -m pytest -q                     # 195 tests
./scripts/launchd.sh status|install|restart         # jobs + public URL
./.venv/bin/python scripts/ops/hourly_scan.py --dry # plan only
./scripts/ops/publish_site.sh                      # refresh local report
bash scripts/security_check.sh                      # secrets/permissions check
make help                                           # one-word commands
```

Key config (`config.yaml`): mode default `draft` (override via `mkgh mode send`);
allowed_auto_categories (17 routine categories); always_escalate (salary,
offer, suspicious, unknown_info); safety caps; followup cadence; calendar.

## 14. External dependencies

- Gmail account: `teachdeepseek@gmail.com` (signed in inside the Chrome profile).
- Chrome CDP on `127.0.0.1:9222` (profile from mk-autoapply).
- GitHub: account `mk-knight23`, `gh` authenticated.
- cloudflared (Homebrew) for the public tunnel.
- AutoApply ledger at `/Users/mkazi/mk-autoapply/applications.csv`.
- Secrets: `google_client_secret.json` (mode 600, gitignored, currently deleted
  client), tokens in macOS Keychain via `google/tokenstore.py`.

## Single-repository cutover

The canonical private `mk-gmail-handler` repository now owns the report source and output. `publish_site.sh` refreshes locally only. The old Pages deployment and local report clone require owner-side retirement after updating the local checkout. Historical references to Pages describe the previous architecture.
