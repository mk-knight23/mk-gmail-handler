# Roadmap — MK Gmail Handler

## Next (v1.0.x, small tested increments)

- Restore Gmail API OAuth when a new Google Cloud OAuth client is available;
  then switch transport to Gmail History API incremental polling (30 s).
- Full-message body retrieval for human threads (browser DOM now, API later).
- Resume attachment in the browser transport (Playwright file input) so
  `request_resume` replies really attach the selected resume.
- Action-Required panel in the dashboard driven by `importance` + `stage`.
- Notify on important events only (Telegram/ntfy) alongside macOS banner.
- Label preview-then-apply + conflict flagging.

## Later

- Task / deadline extraction into a tasks table (assessment due dates).
- Recruiter dedupe by email/phone/name similarity.
- MCP server exposing the tracker to the owner's personal AI.
- Calendar scheduling flow end-to-end once OAuth is restored.

## Non-goals (belong to MK AutoApply)

Job discovery, portal scraping, ATS drivers, application form filling,
application submission, suitability scoring, resume generation, profile
building. See [PRODUCT_BOUNDARIES.md](PRODUCT_BOUNDARIES.md).
