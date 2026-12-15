# GitHub landscape — what similar repos do, and what we should borrow

Research pass (2026-12-15). Scope: repos that automate *job-search email /
recruiter communication*, plus adjacent email-triage agents. Star counts are
from `gh search repos` at time of writing.

## The 10 repos reviewed

| # | Repo | ★ | What it is | What's different about it |
|---|---|---|---|---|
| 1 | `feder-cr/Jobs_Applier_AI_Agent` (AIHawk) | 32.8k | Auto-apply bot (our System 1 analogue) | Resumé→search query, 38 job sources rebuilt every 5h, LLM fit **score 1–5 with confidence**, human picks jobs once, real Firefox fills forms, **keeps a screenshot + page text per application as proof** |
| 2 | `stevenmcconnon/RecruiterResponder` | 0 | Recruiter email responder (IMAP/SMTP, OpenAI) | Extracts **rate + location** from subject/body; **negotiates remote for on-site roles** instead of asking "is it remote?"; **Y/N/S/M** confirmation (yes/no/skip/**modify**); attaches resume; **cleans HTML email**; permanently skips rejected threads |
| 3 | `ElaMCB/virtual-recruiter-reply-bot_ARIA` | 1 | Multi-channel recruiter assistant (Email Gmail API + SMS + Voice) | **Thread-aware full context**, SQLite history, **conversation stages** (initial → screening → negotiation), tracks interview progress, local Ollama or cloud LLM |
| 4 | `glandaDarie/linkedIn-recruiter-reply-bot` | 8 | OpenAI + Selenium replies to recruiter messages | Simple skills/experience-driven reply generator |
| 5 | `manankochar/ai-job-hunter` | 0 | Job discovery + resume matching + recruiter email automation + tracking | Gemini + UiPath RPA end-to-end |
| 6 | `zelda19/ame-email` | 0 | Recruitment email → label automation (Python/Flask + Gmail API) | **Deterministic rule classifier**, **preview proposed labels → user confirms → apply**, **deselect messages**, **flags ambiguous/conflicting labels for review**, "label only, never delete/archive", **47 tests on fictional inboxes**, mock + Gmail share one mailbox interface |
| 7 | `AndreSouza21/email-triage-llm` | 0 | Gmail triage → label → notify (Python) | **Rules + LLM classification with priority + one-line reason**, applies label, **Telegram ping only when important**, **eval set + accuracy measurement**, never deletes/archives |
| 8 | `GiulianoDiGiuseppe/InboxAgent-` (AgentMail) | 0 | LangGraph email assistant with HITL dashboard | **Gmail History API polling every 30s** (incremental, not scraping), **intent + risk level** scoring, **extracts tasks + calendar events**, **always requires human approval before send**, 3-layer memory, **phishing/high-risk blocked before drafting** |
| 9 | `Khushboo886/email-automation` | 0 | Recruitment inbox → extract → Google Sheets (FastAPI) | **PDF/DOCX resume parsing (OCR hook)**, **strict-JSON LLM extraction**, **duplicate detection by email/phone/name similarity**, processing logs + job status API, Docker |
| 10 | `deepakdk29121998-crypto/gmail-ai-agent` | 0 | Gmail assistant: classify, summarise, draft, label, follow-up | **Importance score, "does this need a reply?" decision**, thread summaries, **follow-up reminders + completed tracking**, human approval, replies in-thread |

Adjacent finds: `Amaanafikhan/gmail-job-tracker-mcp` — an **MCP server** that lets
an AI assistant read/update a job-application tracker; several lightweight
job-application-from-Gmail trackers.

## What we already have (so it's not a gap)

- 24-category deterministic classifier + prompt-injection / fraud detection
- application matching to the AutoApply ledger (658 threads linked)
- **policy engine** (single gate for every send) — stronger than anything found
- **provenance-knowledge base** (VERIFIED / APPROVED / UNKNOWN) — nobody else does this
- resume library with ATS-safe variants + role-based selection
- idempotency + duplicate guards + send ledger
- follow-up engine (max 2, 120h/168h cadence, rejection guard)
- Gmail labels + 10 filters, thread triage, dashboard (token-protected), GitHub Pages report
- 204 tests, launchd automation, cloudflared tunnel

## Best of the best — features worth taking (ranked)

1. **Gmail History API polling (30s incremental sync)** — InboxAgent, email-triage.
   Replaces our 5-minute scraping; gives incremental `historyId` deltas instead
   of re-reading pages. Blocked only on OAuth.
2. **"Reply needed?" + importance score + one-line reason per message** —
   deepak's + email-triage. Makes the Action-Required panel honest.
3. **Risk level + phishing block before drafting** — InboxAgent. We have
   suspicious detection; make it a visible risk score and block at draft stage.
4. **Conversation stage tracking** (initial → screening → negotiation → offer) —
   ARIA. Upgrade `threads.status` from open/closed to a real pipeline stage.
5. **Structured extraction: rate, location, remote / on-site** —
   RecruiterResponder. Enables auto-answering "what's your rate?" and a polite
   **remote ask for on-site roles** ("I remote — happy to discuss").
6. **Preview-then-apply label workflow + conflict flagging** — ame-email.
   Before applying Recruit/* labels, show proposed labels; flag ambiguous ones.
7. **Eval harness: labelled sample + accuracy metric** — email-triage, ame-email.
   `docs/RESEARCH` already measured; a fixture set with per-category accuracy
   would let classifier changes be measured instead of asserted.
8. **Notification on important only** — email-triage (Telegram). We have the
   Notifier; add a Telegram/ntfy channel for interview/offer/approval events.
9. **Task + calendar-event extraction from email** — InboxAgent. Pull deadlines
   ("assessment due by …") into a tasks table.
10. **Dedupe by email/phone/name similarity** — Khushboo886. Useful for the
    recruiters table when the same person writes from two addresses.
11. **HTML→text cleaning** — RecruiterResponder. Needed anyway once full-body
    fetch lands.
12. **MCP server exposing the tracker** — gmail-job-tracker-mcp. Lets the user's
    personal AI query "what interviews do I have" against our DB.

## Explicit non-features for us

- Multi-channel SMS/Voice (ARIA) — out of scope; email only.
- Docker/Kubernetes/Redis/Postgres (InboxAgent, Khushboo886) — we stay on SQLite.
- Auto-apply form filling (AIHawk) — that's MK AutoApply's job, not ours.
- LLM-only classification — we keep the deterministic classifier (auditable,
  testable) and use rules first.
