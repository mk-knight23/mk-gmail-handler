# Architecture

## What this system is

A small, deterministic recruitment-email agent with one rule: **code decides
what may be sent; language models only draft the wording.**

```
          ┌──────────────────────────── MK AutoApply (separate repo) ─────────┐
          │  applications.csv · profile.json · answers.json · resumes/        │
          └───────────────────────────────┬──────────────────────────────────┘
                                          │ read-only
                                          ▼
  Gmail  ──►  inbox_scraper  ──►  classifier  ──►  matcher  ──►  policy
                 (CDP or API)     24 categories   application     may it send?
                                                      │
                                    ┌─────────────────┼──────────────────┐
                                    ▼                 ▼                  ▼
                                 reply           escalation          skip
                         (hook + CTA + resume)   (human review)    (robots, spam)
                                    │
                                    ▼
                          browser_mail / gmail  ──►  Gmail + send_ledger
```

## Modules

| Module | Responsibility |
|---|---|
| `classify.py` | 24-category classifier, fraud & prompt-injection detection |
| `matching.py` | map a message to the exact application in the ledger |
| `knowledge.py` | verified/approved/unknown facts about the candidate |
| `resumes.py` | 3 resume families × 2 styles, ATS text, role-based selection |
| `outreach.py` | reply assembly (identity, links, hook line, CTA); hooks live here |
| `threads.py` | thread-level triage: who spoke last, reply owed, follow-up debt |
| `ingest.py` | persist sweep rows into `messages`/`threads`; awaiting-reply query |
| `policy.py` | the permission engine — the only thing that can authorise a send |
| `timeslots.py` | parses proposed interview times, finds free slots |
| `pipeline.py` | orchestration, idempotency, labels, calendar writes |
| `followup.py` | inactivity tracking, capped nudges |
| `db.py` | SQLite schema (WAL), transactions, audit log |
| `google/auth.py` | OAuth PKCE, least-privilege scopes |
| `google/tokenstore.py` | encrypted token storage (Keychain-backed) |
| `google/gmail.py` | Gmail API channel |
| `google/browser_mail.py` | Gmail web-UI channel over CDP (the current transport) |
| `google/cal.py` | Calendar channel; tagged interview events |
| `dashboard/app.py` | localhost dashboard, stdlib HTTP |
| `simulate.py` | offline end-to-end harness with fake Gmail/Calendar |

## What happens when an email arrives

1. **Scrape** — the inbox is read (hourly job, or on demand).
2. **Classify** — 24 categories, e.g. `interview_invitation`, `rejection`,
   `request_resume`, `salary_expectation`, `suspicious`.
3. **Match** — the message is linked to a row in the application ledger
   (company, role, application date).
4. **Triage** — is the sender a human? Is this a robot address? Is it fraud?
   Is there a reply already?
5. **Decide** — `policy.py` says send / draft / escalate / skip.
6. **Compose** — hook line + what-I-do + links + CTA, 5–10 lines.
7. **Attach** — if a resume was requested, `resumes.select(role)` picks the
   ATS-safe variant for that role family.
8. **Send** — through `browser_mail` (or the Gmail API once authorised),
   verifying Gmail's own "Message sent" confirmation.
9. **Record** — `send_ledger` + `audit_log`; the idempotency key makes a repeat
   impossible.

## Data model (SQLite: `data/recruitment.db`)

`companies`, `applications`, `recruiters`, `threads`, `messages`, `decisions`
(with `idempotency_key` UNIQUE), `send_ledger` (decision_id UNIQUE), `approvals`,
`followups`, `calendar_events`, `assessments`, `offers`, `audit_log`, `blocks`.

## Design rules that must not be broken

- Inbound mail is **untrusted input**. Prompt-injection patterns force escalation.
- Facts are `VERIFIED`, `APPROVED` or `UNKNOWN`. `UNKNOWN` is never turned into a
  fact; the reply is withheld and escalated.
- Sensitive categories (`salary_expectation`, `offer`, `unknown_info`,
  `suspicious`) escalate in **every** mode.
- No offer is ever accepted, negotiated or signed by the agent.
- The AutoApply ledger is read-only.
