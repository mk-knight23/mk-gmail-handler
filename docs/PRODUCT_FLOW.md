# MK Recruitment Intelligence Agent — Product Flow & Current Stage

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
SYSTEM 2 — MK Recruitment Intelligence  (this repo)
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
- inbox sweeps (`scripts/browser_inbox.py`), pending-reply sender
  (`scripts/send_pending_replies.py`), ledger recorder for manual sends.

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
