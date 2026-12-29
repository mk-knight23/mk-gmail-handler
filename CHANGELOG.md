# Changelog

All notable changes to **MK Gmail Handler**.
Format follows [Keep a Changelog](https://keepachangelog.com/); versioning follows
[docs/RELEASE_PROCESS.md](docs/RELEASE_PROCESS.md).

## [1.0.1] — 2026-12-30 — CI parity, fail-closed sending, append-only send history

Recovery release. No live sends, no campaign activation.

### Fixed
- **CI dependency parity**: the workflow installed only `pytest pyyaml pypdf`, so
  collection failed on `ModuleNotFoundError: googleapiclient`. Added `requirements.txt`
  and `requirements-dev.txt` (mirroring `pyproject.toml`), CI installs both, and the
  security check now always runs (`if: always()`).
- **Import-light modules**: `googleapiclient` and `playwright` imports moved inside
  functions/constructors (`google/gmail.py`, `google/cal.py`, `scripts/ops/browser_inbox.py`)
  so tests and tooling load without the optional Google stack.
- **Send guard fails closed**: `GmailChannel(..., can_send=...)` refuses `messages().send`
  unless `reconcile.send_enabled(conn, cfg)` is true (no STOP file, not paused through the
  DB, effective mode `send`). `guarded_send` now runs inside one transaction, rejects a
  decision already present in `send_ledger`, and blocks ambiguous recipients through
  `prior_attempt()` across transports.
- **Operator commands refuse to weaken holds**: `mode send` and `resume` exit 2 while
  STOP is present; `approve` requires `send_enabled`. `check`/`status` report `paused`
  true when STOP exists or the DB pause flag is not `0`.
- **Account identity check**: `build_components` refuses to start when the Gmail
  profile does not match the configured mailbox.

### Added
- `send_intent_history` table with AFTER INSERT/UPDATE triggers on `send_intents`
  (append-only outbound reconciliation trail).
- Regression tests in `tests/test_hardening_round2.py` for the guard, double-send
  prevention and STOP/pause interactions.

### Changed
- `tests/test_matching.py` now builds a 10,001-row synthetic ledger fixture instead of
  depending on the private AutoApply `applications.csv` (previously skipped when absent).
- Full suite: 276 passed, 0 skipped. `bash scripts/security_check.sh` passes.

### Known
- `mk-gmail-handler` history still references previously-committed private knowledge
  files (`knowledge/profile.json`, `knowledge/answers.json`, `knowledge/resumes/*`).
  They are untracked at HEAD since `da5d9d9`, but the repository is public; history
  purge requires owner approval and is not part of this release.

## [1.0.0] — 2026-12-15 — Synchronized Product Baseline

Baseline timestamp: `2026-12-15T12:51:02+05:30` (Asia/Kolkata).
First synchronized release of the MK product series, paired with **MK AutoApply v1.0.0**.
Full prior development history (0.1.0 → 0.12.0) is preserved in git and documented
in [docs/HISTORY.md](docs/HISTORY.md).

### Added
- `VERSION` file as the single authoritative version source, read by the package,
  CLI (`--version`), dashboard (`/api/health`), website, changelog and GitHub release.
- SEO layer on the report website: meta description/keywords, canonical URL,
  Open Graph, Twitter card, JSON-LD `SoftwareApplication`, `robots.txt`, `sitemap.xml`.
- Product story sections on the website: what it does, workflow, features, tech stack.
- `docs/RELEASE_PROCESS.md`, `docs/ROADMAP.md`, `CONTRIBUTING.md`, `AGENTS.md`,
  `CLAUDE.md`, `config.example.yaml`, `.github/workflows/ci.yml`.
- Structured recruiter-fact extraction (`extract.py`): rate, location, work mode,
  timezone, deadline — plus a polite remote note for on-site/hybrid roles.
- Conversation stage (`initial → screening → interview → offer → closed`) and
  importance score (0–1) on every thread.
- Classifier eval harness: `scripts/analysis/eval_classifier.py` — 24/24 = 100 %.
- `textutil.html_to_text()` cleaner; ingest stores cleaned snippets.
- Public `/report` route on the dashboard.
- Public report site served from this repository via GitHub Pages (`main:/docs`).

### Changed
- `docs/BOUNDARIES.md` → `docs/PRODUCT_BOUNDARIES.md`; `SECURITY.md` moved to repo root.
- Repository description, homepage and topics set for discoverability.
- One repository: the separate `mk-gmail-handler-report` repository is retired
  (archived; its old Pages URL redirects here).

### Fixed
- Hourly scraper path after the scripts reorg (`scripts/ops/browser_inbox.py`) and
  `scrape()` now fails on a non-zero scraper exit instead of reading a stale snapshot.
- Location/deadline extractor regex bugs (missing `re.I`, words before "by").

### Known limitations (documented honestly)
- **Gmail OAuth is unavailable** (the OAuth client was deleted server-side). The
  working transport is signed-in Chrome over CDP; full-message retrieval via the
  Gmail API and Google Calendar scheduling remain unverified until OAuth is restored.
- **Resume attachments work in the API pipeline but not in the browser transport**
  (`browser_mail.py` never touches attachments).
- GitHub Pages on a private repository requires a paid plan; this repository is
  public by owner decision so the sanitized report can be hosted.

## Earlier history

See [docs/HISTORY.md](docs/HISTORY.md) for the pre-1.0 development log.
