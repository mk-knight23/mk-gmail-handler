# Reply Playbook

Exactly what the agent writes, and the research-backed reasons.

## The shape of every reply

Five to ten non-empty lines, in this order:

1. Greeting — first name only if it is genuinely a person's name.
2. One line of thanks for their time.
3. Three lines on what I do (grounded in resume/profile).
4. **One hook** — specific to their company or the role.
5. **One call-to-action** — the concrete next step.
6. Links — portfolio · GitHub · LinkedIn.
7. Sign-off — "Kazi Musharraf · AI Engineer".

Rules enforced by tests: name present, website present, GitHub present, 5–10
lines, subject is a `Re:` reply, no invented facts.

## Hooks

| Situation | Hook |
|---|---|
| Company has a verified note (`COMPANY_NOTES`) | that note, verbatim |
| Company + role known, no note | "The {role} role at {company} sits right where my work already lives — agentic systems, retrieval and production engineering." |
| Role only | "The {role} role lines up closely with the work I do every day…" |
| Neither | role-agnostic fit line |

The agent **never invents company facts**. If a note is missing, the hook talks
about the role, which the application ledger supports.

## Calls to action, by category

| Category | CTA |
|---|---|
| `interview_invitation` | "Happy to jump on a call — I'm on IST (UTC+5:30) and can flex to your working hours. Send the slot that suits you and I'll confirm straight away." |
| `interview_scheduling` | "I'm on IST (UTC+5:30). Send two or three windows… and I'll confirm the one that fits best." |
| `availability_inquiry` | "I'm on IST (UTC+5:30) and can flex to your working hours — happy to do mornings or evenings your time." |
| `interview_confirmation` | "Confirmed — I'll be there." |
| `request_resume` | "I've attached my resume for this role. If a different variant is more useful (AI engineering, client/consulting or support), say the word…" |
| `recruiter_interest` | "I'd welcome a short intro call this week… tell me the role and I'll confirm fit in writing first." |
| `technical_screening` | "Happy to answer these in writing or on a call — whichever is faster for you." |
| `assessment_invitation` | "I'll complete the assessment and come back to you. If there's a deadline, let me know and I'll work to it." |
| `rejection` | "If something opens on your team where applied AI or production engineering is the focus, I'd be glad to be considered again." |

## Tone

Positive, interested, professional, respectful, friendly, clear, concise,
confident, cooperative. Never desperate, never argumentative, never negative.
Never a wall of text.

## What the agent never does

- Never negotiates salary, accepts an offer, signs an NDA, or commits to a slot
  without the human's approval.
- Never answers a question it has no verified/approved answer for — it escalates.
- Never replies to `no-reply@`, `careers@` or ATS mailer addresses.
- Never claims experience, certifications or projects that are not in the
  resume/profile/answers.
- Never sends two replies to the same person about the same thing.

## Which resume goes with which reply

| Role signals | Family | File |
|---|---|---|
| AI / ML / LLM / agent / backend / platform / Python | `ai` | AI Engineer — Classic (ATS) |
| client / consulting / contract / freelance / solutions | `client` | AI Client — Classic (ATS) |
| support / customer / success / service desk | `support` | Remote Support — Classic (ATS) |

Classic (single column) is attached by default; the Visual edition is only used
when a human design-forward profile is explicitly appropriate.
