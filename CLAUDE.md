# CLAUDE.md

This repository's agent instructions are maintained in **[AGENTS.md](AGENTS.md)** —
read it first.

Critical points (full detail in AGENTS.md):

- MK Gmail Handler is an independent product. **Never modify MK AutoApply**.
- Never send real recruiter email to test (`dry_run` or `draft` mode only).
- Never commit secrets, tokens, `data/` or `logs/`.
- Never kill/restart the shared Chrome on 127.0.0.1:9222.
- Run `.venv/bin/python -m pytest -q` and `bash scripts/security_check.sh`
  before committing; all tests must stay green.
- One authoritative version: root `VERSION` (currently `1.0.0`); bump per
  `docs/RELEASE_PROCESS.md`.
