# MK Gmail Handler

**v1.0.68 — Recruitment communication and aggregate reporting**

MK Gmail Handler owns everything that happens *after* you apply: it watches
Gmail continuously, sorts every message into the right place, understands what
the recruiter is asking, answers from a verified knowledge base, attaches the
right resume, and moves the conversation to an interview — or escalates to you
when a human decision is needed.

It is a **separate product** that depends on **MK AutoApply** (which finds jobs
and submits applications). It reads AutoApply's ledger and profile, and never
writes to them.

## At a glance

| Metric | Value |
|---|---|
| Applications submitted (MK AutoApply ledger) | 2,157 |
| Recruiter responses (genuine) | 187 threads of 1,148 |
| Reply rate | **8.7 %** |
| Interview invitations | 11 (5.9 % of replies) |
| Replies sent by the agent | 27 |
| Rejections handled | 37 |
| Tests | **215 passing** |

**Report**: [live GitHub Pages](https://mk-knight23.github.io/mk-gmail-handler/) (built from `docs/` in this repository) ·
health check `./.venv/bin/python mk_gmail_handler.py check`

```
MK AutoApply  ──submits──▶  employer ATS
      │
      └── applications.csv · profile.json · answers.json · resumes/  (read-only)
                                    │
                                    ▼
MK Gmail Handler  ◀── Gmail ───────┘
      ├─ classifies every inbound message (24 categories)
      ├─ sorts mail into Recruit/* labels + Gmail filters
      ├─ matches each message to the exact submitted application
      ├─ answers routine questions from a verified knowledge base
      ├─ picks the right resume + ATS text for the role
      ├─ replies with a researched hook and a concrete call to action
      ├─ proposes interview slots against Google Calendar
      └─ escalates anything consequential to you
```

## Documentation

Start at **[docs/README.md](docs/README.md)** — it indexes everything:

| Doc | What it answers |
|---|---|
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | how an email becomes a reply |
| [OPERATIONS.md](docs/OPERATIONS.md) | run, pause, debug, recover |
| [SECURITY.md](SECURITY.md) | what is protected and how |
| [PRODUCT_BOUNDARIES.md](docs/PRODUCT_BOUNDARIES.md) | the contract with MK AutoApply |
| [CHANGELOG.md](CHANGELOG.md) | what changed in each release |
| [ROADMAP.md](docs/ROADMAP.md) | what's next |
| [RELEASE_PROCESS.md](docs/RELEASE_PROCESS.md) | versioning and release steps |
| [REPLY-PLAYBOOK.md](docs/REPLY-PLAYBOOK.md) | exactly what the agent writes |
| [scripts/README.md](scripts/README.md) | which script does what |
| [RESEARCH.md](docs/RESEARCH.md) | what the research said, and what we changed |
| [HISTORY.md](docs/HISTORY.md) | product history, discovery notes and changelog |

`make help` lists the one-word commands.

For a fresh checkout, copy `config.example.yaml` to `config.yaml` and configure private paths locally. Keep automation paused.

## Links

| What | Where |
|---|---|
| Product repo | https://github.com/mk-knight23/mk-gmail-handler |
| Public report site | https://mk-knight23.github.io/mk-gmail-handler/ (GitHub Pages, same repo, `docs/`) |
| Private dashboard | Loopback only on port 8797, token required |
| Companion product — MK AutoApply | `/Users/mkazi/mk-autoapply` (source of the application ledger) |

## Knowledge base (shared with MK AutoApply)

Both products read the same facts about the candidate. This repo keeps a
vendored copy in `knowledge/`:

| File | What |
|---|---|
| `knowledge/profile.json` | identity, headline, links, education, certifications |
| `knowledge/answers.json` | 496-rule answer bank (sponsorship, notice, skills…) |
| `knowledge/resumes/{ai,client,support}/` | 6 resume PDFs (classic + visual) |

`scripts/setup/sync_knowledge.py` re-syncs them from MK AutoApply whenever
that copy changes. The application ledger (`applications.csv`, 6.8 MB) is
**not** vendored — it is read live, read-only, from MK AutoApply.

## Status
| Component | State |
|---|---|
| Classification (24 categories) | working, fixtures verified |
| Application matching | working against the real ledger |
| Verified professional knowledge base | working (profile + 496-rule answer bank) |
| Resume library + ATS text | working (3 families × 2 styles) |
| Reply hooks + calls-to-action | working, per category |
| Permission policy engine | working |
| Follow-up engine | working (capped, auto-stops) |
| Duplicate prevention / idempotence | proven (second pass produces 0 outputs) |
| Gmail transport | **browser automation over CDP** (API unauthenticated) |
| Google Calendar | implemented, not yet exercised |
| Dashboard | working, localhost:8797 |
| launchd deployment | installed (hourly job + dashboard) |
| Test suite | **192 passing** |

**The one blocker:** Google deleted the OAuth client this machine was using
(`authError=deleted_client`). Mail runs through the signed-in Chrome profile.
Restoring OAuth moves everything onto the API. See [Authorization](#authorization).

## Quick start

```bash
cd /Users/mkazi/mk-gmail-handler

./.venv/bin/python mk_gmail_handler.py check       # readiness report
./.venv/bin/python mk_gmail_handler.py simulate    # full offline run
./.venv/bin/python mk_gmail_handler.py test        # 173 tests
./.venv/bin/python mk_gmail_handler.py run --once  # one inbox scan
./.venv/bin/python mk_gmail_handler.py dashboard   # http://127.0.0.1:8797
```

Operational scripts:

```bash
./scripts/launchd.sh install              # load hourly job + dashboard
./.venv/bin/python scripts/setup/build_resume_library.py   # ATS text + manifest
./.venv/bin/python scripts/ops/browser_inbox.py --fresh  # sweep the inbox
./.venv/bin/python scripts/ops/send_pending_replies.py   # send queued replies
```

## Resume library

Resumes come from AutoApply (`resumes/{ai,client,support}/`) and are indexed by
`gmail_handler.resumes`:

| Family | Use for |
|---|---|
| `ai` | AI / ML / LLM engineer, backend, platform |
| `client` | AI solutions consultant, contract, freelance |
| `support` | remote technical support, customer service |

Each family ships a **Classic** (ATS-safe, attached by default) and a
**Visual Profile** edition. `ResumeLibrary.select(role_text)` scores the role
against each family and returns the best ATS-safe resume.
`scripts/setup/build_resume_library.py` writes plain-text copies to
`data/resumes/ats/` plus `data/resumes/manifest.json`.

## Reply composition

Reply composition lives in `gmail_handler.outreach` (hooks included):

- **hook** — one specific line about the company or role (a verified note when
  we have one; never invented);
- **CTA** — one concrete next step per message type (interview invite → "send
  the slot and I'll confirm"; resume request → "attached, say the word for a
  different variant"; rejection → a gracious close);
- **subject** — short, thread-correct `Re:`.

Every reply stays 5–10 lines and carries name + what-I-do + website/GitHub/LinkedIn.
It never states facts that are not VERIFIED or APPROVED.

## Authorization

The account is signed in inside the AutoApply Chrome profile, but the OAuth
*client* is gone. To restore the API path:

1. Open <https://console.cloud.google.com/apis/credentials> (as
   the authorized mailbox) and accept the Cloud Terms of Service if prompted.
2. Create a project, enable **Gmail API** and **Google Calendar API**.
3. **OAuth consent screen** → External → add `the authorized mailbox` as a test user.
4. **Credentials → Create credentials → OAuth client ID → Desktop app → Download JSON.**
5. `./.venv/bin/python mk_gmail_handler.py authorize --client-secret <file>`

Scope is the minimum: `gmail.modify`, `gmail.send`, `calendar.events`.

## Operating modes

| Mode | Behaviour |
|---|---|
| `dry_run` | Classify, match, decide — write nothing outbound. |
| `draft` | Write replies as Gmail drafts for human review. Default. |
| `send` | Send automatically, only allowlisted categories, above the confidence threshold, with a matched application, inside rate caps. |

Sensitive categories (`salary_expectation`, `offer`, `unknown_info`,
`suspicious`) escalate in **every** mode. There is no code path that lets them
auto-send.

### Emergency stop

```bash
./.venv/bin/python mk_gmail_handler.py pause
touch /Users/mkazi/mk-gmail-handler/STOP
./.venv/bin/python mk_gmail_handler.py resume
rm /Users/mkazi/mk-gmail-handler/STOP
```

## Hourly reply automation

`com.mkazi.recruitagent` runs **every hour**: scan new mail → classify → match to
the application ledger → reply.

```bash
./scripts/launchd.sh status
tail -f logs/hourly.out.log
./.venv/bin/python scripts/ops/hourly_scan.py --dry         # plan only, no writes
./.venv/bin/python scripts/ops/hourly_scan.py --mode draft  # write Gmail drafts
./.venv/bin/python scripts/ops/hourly_scan.py --mode send   # actually send
```

**Who gets a reply.** Only a real person with a human inbox. `no-reply@`,
`notifications@`, `careers@` and every ATS/mailer domain are skipped — replying
to unmonitored ATS addresses is wasted and hurts sender reputation.

**Duplicate protection** — three independent layers:

1. `decisions.idempotency_key` per message
2. `already_replied()` — same recipient+subject, or any reply to that person within 24h
3. the Gmail search excludes `-in:sent -in:drafts`

## Safety model

Deterministic code, not the language model, decides whether mail may be sent.

- **Duplicate prevention** — `messages.id`, `decisions.idempotency_key` and
  `send_ledger.decision_id` are all UNIQUE. A restart mid-run cannot double-send.
- **Rate caps** — per hour, per day, per thread (`safety` block in `config.yaml`).
- **Truth discipline** — facts are `VERIFIED` (resume/profile), `APPROVED`
  (user-authored answers) or `UNKNOWN`. Unknown never becomes a fact.
- **Prompt-injection defence** — inbound mail is untrusted input; injection
  patterns force escalation and are never obeyed.
- **Fraud screening** — fee/wire/crypto requests, identity-document requests,
  credential phishing → quarantine, no reply.
- **Calendar honesty** — a proposed time is accepted only if it parses and the
  calendar shows no conflict.
- **No offer authority** — offers are recorded, summarised and escalated.
- **Sender exclusion** — `blocks` table plus `safety.blocked_domains`.

## Architecture

| Path | Role |
|---|---|
| `src/gmail_handler/config.py` | Config accessors, env overrides |
| `src/gmail_handler/db.py` | SQLite schema, WAL, transactions, audit log |
| `src/gmail_handler/classify.py` | 24-category deterministic classifier + fraud/injection detection |
| `src/gmail_handler/matching.py` | Ledger import; email→application matching |
| `src/gmail_handler/knowledge.py` | Professional KB with provenance enforcement |
| `src/gmail_handler/resumes.py` | Resume library, ATS text, role-based selection |
| `src/gmail_handler/outreach.py` | Reply assembly + hooks, calls-to-action, subject shaping |
| `src/gmail_handler/threads.py` | Thread-level triage: reply owed, follow-up debt |
| `src/gmail_handler/ingest.py` | Persist messages/threads; awaiting-reply query |
| `src/gmail_handler/policy.py` | Permission engine — the only thing that can authorise a send |
| `src/gmail_handler/timeslots.py` | Proposed-time parsing; free-slot proposal |
| `src/gmail_handler/pipeline.py` | Orchestration; idempotence; labels; calendar writes |
| `src/gmail_handler/followup.py` | Inactivity tracking, capped nudges |
| `src/gmail_handler/google/auth.py` | OAuth (PKCE), least-privilege scopes |
| `src/gmail_handler/google/tokenstore.py` | Keychain-backed encryption |
| `src/gmail_handler/google/gmail.py` | Gmail API channel |
| `src/gmail_handler/google/browser_mail.py` | Gmail web-UI channel over CDP |
| `src/gmail_handler/google/cal.py` | Calendar channel; tagged interview events |
| `src/gmail_handler/dashboard/app.py` | Localhost dashboard, stdlib HTTP |
| `src/gmail_handler/simulate.py` | Offline end-to-end harness |
| `tests/` | 173 tests |

Deliberate split: **AI reasoning for interpretation and language**,
**deterministic code for permissions, duplicate checks, conflict detection and
sending**.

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
triage [--limit N]        thread triage: what do we owe a reply to?
test [-k EXPR]
```

## Data

`data/recruitment.db` (SQLite, WAL) — companies, applications, recruiters,
threads, messages, decisions, send_ledger, approvals, followups,
calendar_events, assessments, offers, audit_log, blocks.

The AutoApply ledger is **only ever read** (`/Users/mkazi/.mk-autoapply-live`).

## Deployment

```bash
./scripts/launchd.sh install     # hourly scanner + dashboard
./scripts/launchd.sh status
./scripts/launchd.sh uninstall
```

Logs: `logs/hourly.out.log`, `logs/dashboard.out.log`,
`logs/notifications.log`.

Honest caveat: this runs on this Mac. For true 24/7 the same code runs on an
always-on host — the only machine-specific pieces are the launchd plists and
Keychain token storage.

## Limitations

- Push notifications (Pub/Sub) are not wired; the agent polls hourly.
- Proposed interview times are parsed from English text. Ambiguous → ask, never guess.
- The classifier is rule-based and auditable; novel phrasings fall to `other`.
- Attachment safety checks presence and type, not content.

## Single-repository reporting

The report generator and its output live in this repository. `scripts/ops/publish_site.py`-driven `publish_site.sh` rebuilds `site/index.html`, writes the same file to `docs/index.html`, commits and pushes to `main`; GitHub Pages serves `main:/docs` at https://mk-knight23.github.io/mk-gmail-handler/. Only sanitized aggregate data is published (recruiter names and addresses are stripped). The former `mk-gmail-handler-report` repository is archived and unused.
