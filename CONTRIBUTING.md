# Contributing — MK Gmail Handler

This is an independent product; **MK AutoApply** is a separate repository and
must not be modified from here (see `docs/PRODUCT_BOUNDARIES.md`).

## Before you change anything

- Read `docs/ARCHITECTURE.md` and `docs/PRODUCT_BOUNDARIES.md`.
- Run the tests: `./.venv/bin/python -m pytest -q`
- Run the security check: `bash scripts/security_check.sh`

## Rules

- Fix bugs before features. Keep the architecture lightweight (Python + SQLite).
- Every behaviour change needs a test. TDD: write the failing test first.
- Never send real recruiter email to test — use `--mode dry_run` / `draft`.
- Never commit secrets, tokens, `data/`, `logs/` or `google_client_secret.json`.
- Never kill or restart the shared Chrome (AutoApply's browser session).
- Commit style: short imperative subject line; body explains why.
- A pre-commit hook runs `scripts/security_check.sh`.

## Releasing

See `docs/RELEASE_PROCESS.md` — bump `VERSION` by +0.0.1, update `CHANGELOG.md`,
tag, create a GitHub release, rebuild the report.
