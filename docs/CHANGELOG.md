# Changelog

## 0.2.0 — MK Gmail Handler (rename + product hardening)

- Renamed the product from "MK Recruitment Intelligence Agent" to **MK Gmail Handler**.
- Package `recruit` → `gmail_handler`; CLI `recruit.py` → `mk_gmail_handler.py`.
- Added `pyproject.toml`, `LICENSE`, `.editorconfig`, `Makefile`, `.gitignore`.
- New: `resumes.py` — 3 resume families × 2 styles, ATS text extraction, role-based selection.
- New: `hooks.py` — per-category call-to-action, hook line, subject shaping.
- `outreach.py` wired to hooks; category passed through `hourly_scan.py` and `reply_batch.py`.
- Fixed stale AutoApply paths (the ledger moved to `/Users/mkazi/mk-autoapply`) — restored 8 failing tests.
- Reorganised `scripts/` into `ops/`, `labels/`, `analysis/`, `setup/`, `legacy/`.
- Archived 43 old data snapshots into `data/archive/`.
- Docs set: `docs/README.md`, `ARCHITECTURE.md`, `OPERATIONS.md`, `SECURITY.md`,
  `REPLY-PLAYBOOK.md`, `scripts/README.md`, `CHANGELOG.md`.
- Security: `scripts/security_check.sh`, `.githooks/pre-commit`, permission hardening.
- Tests: 147 → **173 passing**.

## 0.1.0 — first live version (December 2026)

- Core engine: classifier (24 categories), matching, knowledge base, policy, compose,
  follow-up, calendar, Gmail, dashboard, launchd.
- Gmail API auth lost (`deleted_client`) → added CDP browser transport (`browser_mail.py`).
- First live replies; bounce detection; Sent-folder reconciliation.
- 9 Recruit/* labels + Gmail filters with backfill.
- Hourly launchd job, dashboard on :8787.
