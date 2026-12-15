# Research — how recruiters get answered, and what we changed

Compiled for the 0.8.0 upgrade. Sources: Gmail sender guidelines, 2025–26 cold
email benchmarks, recruiter-ghosting playbooks, deliverability studies.

## Findings that changed the product

| Finding | Source signal | What we changed |
|---|---|---|
| Follow-up timing: first nudge **5–7 business days** after sending, then a full **7 days** before the second; never more than two | Multiple 2026 follow-up playbooks, Hire Resume 34% reply-rate study | `config.yaml` `followup.first_after_hours` 96 → **120**, `min_gap_hours` 96 → **168** |
| Recruiter replies arrive fast — most within 2 days of an opener — so replies to us must go out immediately | "Candidate response time to recruiter emails: 2.1 days" | Hourly job already replies same-hour; no change needed |
| Personalised subject/body lifts reply rates ~**+142%**; first-name subject ≈ **43%** reply | Woodpecker 1M+ emails; Belkins 5.5M emails | Reply subject stays `Re: <thread>` (correct for replies); hook line already named to the company/role |
| Ghosted candidates who ask *"let me know so I can plan accordingly"* get more responses | gitGood.dev ghosting playbook | Second follow-up wording now says "**so I can plan accordingly** and focus my attention elsewhere" |
| Keep links per email **≤ 3** — more reads as promotional and hurts inbox placement | Suped / deliverability studies | We already send exactly 3 (portfolio · GitHub · LinkedIn) — kept at the cap, documented |
| Gmail bulk-sender rules: spam rate **< 0.3%**, consistent pace, modest volume | Gmail sender guidelines | Caps already conservative: 12/hour, 40/day, 3 per thread |

## Product decisions from the research

- **Never nag**: 2 follow-ups maximum, then the thread is closed for follow-up
  (already enforced by `followup.py` caps).
- **Never chase a rejection**: `exclude_categories` blocks rejection / offer /
  suspicious threads.
- **Personalisation without fabrication**: the hook uses a verified company
  note when we have one, else speaks about the role — never invents facts.
- **Response rate is now a first-class metric** on the website
  (`response_rate`, `interview_rate`) so we can see whether the reply strategy
  is actually moving the funnel.

## What the numbers say right now

| Metric | Value |
|---|---|
| Applications submitted (AutoApply ledger) | 2,157 |
| Recruiter responses | 1,148 |
| Response rate (replies ÷ applications) | **53.2 %** |
| Interview invitations | 11 |
| Interview rate (interviews ÷ replies) | 1.0 % |
| Replies sent by the agent | 27 |
| Rejections received | 37 |

## Sources

- Gmail Help — *Email sender guidelines* (spam rate < 0.3 %, sending limits)
- Hire Resume — *Follow-Up Emails That Got a 34% Reply Rate* (business-day timing)
- JobWizard — *Follow Up Email to Recruiter: Reply-First Timing Plan* (5–10 business days)
- CopyCrest Research — *Cold Email Benchmarks 2025* (personalised reply rates)
- Belkins 2025 — subject line study, 5.5M cold emails
- gitGood.dev — *Recruiter Ghosting: The Polite Follow-Up That Works*
- Suped / deliverability studies — link count and spam placement
- Indeed / WayUp — recruiter ghosting playbooks
