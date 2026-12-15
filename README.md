# MK Recruitment Intelligence Agent

Autonomous recruitment-email agent for **teachdeepseek@gmail.com**.

This is not a rebuild of AutoApply. AutoApply finds jobs and submits applications;
this system owns everything that happens *after* the submission — recruiter replies,
screening questions, interview scheduling, follow-ups, and the record of it all.

```
SYSTEM 1  MK AutoApply  ──submits──▶  employer ATS
                    │
                    └── applications.csv (read-only) ──▶  imported into this agent
                                                                    │
SYSTEM 2  MK Recruitment Intelligence  ◀── Gmail ───────────────────┘
                    ├─ classifies inbound recruiter mail (24 categories)
                    ├─ matches it to the exact submitted application
                    ├─ answers routine mail from a verified knowledge base
                    ├─ books interviews against Google Calendar
                    ├─ escalates anything consequential to the human
                    └─ keeps a full audit trail
```

## Status

| Component | State |
|---|---|
| Classification (24 categories) | working, 18 fixtures verified |
| Application matching (12,245 apps) | working against the real ledger |
| Verified professional knowledge base | working (resume + profile + answer bank) |
| Permission policy engine | working, 21 direct tests |
| Response composition | working, all categories |
| Follow-up engine | working (capped, auto-stops) |
| Google Calendar integration | implemented |
| Gmail integration | implemented — **blocked on OAuth credentials** |
| Duplicate prevention / idempotence | proven (second pass produces 0 outputs) |
| Dashboard | working, localhost:8787 |
| launchd deployment | installed |
| Test suite | **106 passing** |

**The one blocker:** Google deleted the OAuth client this machine was using
(`authError=deleted_client`). A new OAuth client must be created in Google Cloud
Console before Gmail/Calendar go live. See [Authorization](#authorization).

## Quick start

```bash
cd /Users/mkazi/mk-recruitment-agent

./.venv/bin/python recruit.py check            # readiness report
./.venv/bin/python recruit.py simulate         # full offline run, no credentials
./.venv/bin/python recruit.py test             # 106 tests
./.venv/bin/python recruit.py authorize        # OAuth (see below)
./.venv/bin/python recruit.py run --once       # one inbox scan
./.venv/bin/python recruit.py dashboard        # http://127.0.0.1:8787
```

## Authorization

The account is already signed in inside the AutoApply Chrome profile, but the
OAuth *client* is gone. To restore it:

1. Open <https://console.cloud.google.com/apis/credentials> (signed in as
   teachdeepseek@gmail.com) and accept the Cloud Terms of Service if prompted.
2. Create a project (any name), then **APIs & Services → Library** → enable
   **Gmail API** and **Google Calendar API**.
3. **OAuth consent screen** → External → app name (e.g. `MK Recruitment Agent`),
   your email as support + developer contact → Save. Under **Test users**, add
   `teachdeepseek@gmail.com`.
4. **Credentials → Create credentials → OAuth client ID → Desktop app → Create**
   → **Download JSON**.
5. Hand the file to the agent:

```bash
./.venv/bin/python recruit.py authorize --client-secret ~/Downloads/client_secret_XXXX.json
./.venv/bin/python recruit.py authorize                  # prints the consent URL
./.venv/bin/python recruit.py authorize --code '<redirected URL or code>'
./.venv/bin/python recruit.py authorize --status          # verify
```

Scope requested is the minimum that does the job — `gmail.modify`, `gmail.send`,
`calendar.events`. No Drive, Sheets, Docs or Contacts access.

The refresh token is encrypted at rest with a Fernet key held in the macOS
Keychain (`security`), mode 0600. A copy of `data/` alone is useless.

## Operating modes

| Mode | Behaviour |
|---|---|
| `dry_run` | Classify, match, decide — write nothing outbound. Safe shake-out. |
| `draft` | Write replies as Gmail **drafts** for human review. Default. |
| `send` | Send automatically, but **only** allowlisted categories, above the confidence threshold, with a matched application, and inside rate caps. |

```bash
./.venv/bin/python recruit.py mode draft
./.venv/bin/python recruit.py mode send
```

Sensitive categories (`salary_expectation`, `offer`, `unknown_info`,
`suspicious`) escalate in **every** mode. There is no code path that lets them
auto-send.

### Emergency stop

```bash
./.venv/bin/python recruit.py pause      # operator pause, survives restarts
touch /Users/mkazi/mk-recruitment-agent/STOP   # hard stop, checked per message
./.venv/bin/python recruit.py resume
rm /Users/mkazi/mk-recruitment-agent/STOP
```

## Hourly reply automation

`com.mkazi.recruitagent` runs **every hour**: scan new mail → classify → match to
the application ledger → reply.

```bash
./scripts/launchd.sh status
tail -f logs/hourly.out.log
./.venv/bin/python scripts/hourly_scan.py --dry        # plan only, no writes
./.venv/bin/python scripts/hourly_scan.py --mode draft # write Gmail drafts
./.venv/bin/python scripts/hourly_scan.py --mode send  # actually send
```

**Who gets a reply.** Only a real person with a human inbox. `no-reply@`,
`notifications@`, `careers@` and every ATS/mailer domain (Greenhouse, Workable,
Lever, Ashby, SmartRecruiters, ZipRecruiter, Wellfound, Paylocity, Crelate,
Breezy, iCIMS, Apploi, Manatal) are skipped — replying to unmonitored ATS
addresses is wasted and hurts sender reputation, and bulk-replying to hundreds
of receipts reads as spam.

**What the reply contains** (5–10 lines, enforced by tests): name · three lines
on what he does · one line about *their* company (verified facts only, never
invented) · website + GitHub + LinkedIn · a close.

**Duplicate protection** — three independent layers:
1. `decisions.idempotency_key` per message
2. `already_replied()` — same recipient+subject, or *any* reply to that person
   within 24h
3. the Gmail search excludes `-in:sent -in:drafts` (without this, our own
   outgoing replies reappear as inbound mail and get answered again — a real
   bug that was caught and fixed)

## Safety model

Deterministic code, not the language model, decides whether mail may be sent.

- **Duplicate prevention** — `messages.id`, `decisions.idempotency_key` and
  `send_ledger.decision_id` are all UNIQUE. Re-delivering a message, or
  restarting mid-run, cannot produce a second send.
- **Rate caps** — per hour, per day, and per thread (`safety` block in
  `config.yaml`).
- **Truth discipline** — facts are `VERIFIED` (resume/profile), `APPROVED`
  (user-authored answers) or `UNKNOWN`. Unknown never becomes a fact; the reply
  is withheld and the item escalated.
- **Prompt-injection defence** — inbound mail is untrusted input. Injection
  patterns force escalation and are never obeyed.
- **Fraud screening** — fee/wire/crypto requests, identity-document requests,
  credential phishing, WhatsApp/Telegram channel shifts → quarantine, no reply.
- **Calendar honesty** — a proposed time is only accepted if it parses *and*
  the calendar shows no conflict. Unparseable or unverifiable → ask, never assume.
- **No offer authority** — offers are recorded, summarised and escalated. The
  agent never accepts, signs or negotiates.
- **Sender exclusion** — `blocks` table plus `safety.blocked_domains`.

## Architecture

| Path | Role |
|---|---|
| `src/recruit/config.py` | Config accessors, env overrides |
| `src/recruit/db.py` | SQLite schema, WAL, transactions, audit log |
| `src/recruit/classify.py` | 24-category deterministic classifier + fraud/injection detection |
| `src/recruit/matching.py` | Ledger import; email→application matching |
| `src/recruit/knowledge.py` | Professional KB with provenance enforcement |
| `src/recruit/compose.py` | Reply generation, personality, per-category templates |
| `src/recruit/policy.py` | Permission engine — the only thing that can authorise a send |
| `src/recruit/timeslots.py` | Proposed-time parsing; free-slot proposal |
| `src/recruit/pipeline.py` | Orchestration; idempotence; labels; calendar writes |
| `src/recruit/followup.py` | Inactivity tracking, capped nudges |
| `src/recruit/google/auth.py` | OAuth (PKCE), least-privilege scopes |
| `src/recruit/google/tokenstore.py` | Keychain-backed encryption |
| `src/recruit/google/gmail.py` | Gmail channel (the only place mail is touched) |
| `src/recruit/google/cal.py` | Calendar channel; tagged interview events |
| `src/recruit/dashboard/app.py` | Localhost dashboard, stdlib HTTP |
| `src/recruit/simulate.py` | Offline end-to-end harness |
| `tests/` | 106 tests, including the 18 required scenarios |

Deliberate split: **AI reasoning for interpretation and language**, **deterministic
code for permissions, duplicate checks, conflict detection and sending**.

## CLI reference

```
check                     readiness: auth, ledger, db, counts
authorize [--client-secret|--code|--status|--revoke]
import-ledger             import applications.csv (idempotent, read-only source)
run [--once|--loop] [--lookback N] [--max N] [--query Q]
status                    counts, categories, recent activity
mode [dry_run|draft|send]
pause | resume
approvals list|show|approve|reject <decision_id>
followups [--create]
dashboard [--port N]
simulate [--mode ...] [--json]
test [-k EXPR]
```

## Data

`data/recruitment.db` (SQLite, WAL) — companies, applications, recruiters,
threads, messages, decisions, send_ledger, approvals, followups, calendar_events,
assessments, offers, audit_log, blocks.

The AutoApply ledger is **only ever read**. Nothing in this project writes to
`/Users/mkazi/Dec AutoApply`.

## Deployment

```bash
./scripts/launchd.sh install     # scanner (every 5 min) + dashboard
./scripts/launchd.sh status
./scripts/launchd.sh uninstall
```

Logs: `logs/agent.out.log`, `logs/agent.err.log`, `logs/dashboard.err.log`,
`logs/notifications.log`.

Honest caveat: this runs on this Mac. It survives process crashes, sleeps and
restarts, but not the machine being powered off. For true 24/7 the same code
runs unchanged on any always-on Linux host with Docker/systemd — the only
machine-specific pieces are the launchd plists and Keychain token storage.

## Limitations

- Push notifications (Pub/Sub) are not wired; the agent polls every 5 minutes.
  Recovery is unaffected because state is in SQLite, not in a browser or queue.
- Proposed interview times are parsed from English text. Anything ambiguous is
  deliberately *not* guessed — the agent asks.
- The classifier is rule-based and auditable by design. Novel phrasings can
  fall through to `other`, which drafts rather than sends.
- Attachment safety currently checks presence and type, not content.
