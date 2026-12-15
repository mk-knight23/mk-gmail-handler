# AGENTS.md — instructions for coding agents

This repository is **MK Gmail Handler** (Product 02), an independent product.
Its sibling **MK AutoApply** (Product 01) lives in a separate repository —
never modify it.

## Read first

1. `docs/PRODUCT_BOUNDARIES.md` — strict product split; do not build job
   discovery, form filling, submission, suitability scoring, resume generation.
2. `docs/ARCHITECTURE.md` — how an email becomes a reply.
3. `docs/OPERATIONS.md` — run, pause, debug.

## Commands

```bash
./.venv/bin/python -m pytest -q                       # 215 tests, must stay green
bash scripts/security_check.sh                        # must print SECURITY CHECK PASSED
./.venv/bin/python mk_gmail_handler.py triage         # thread triage + notes
./.venv/bin/python scripts/analysis/eval_classifier.py # classifier accuracy (24/24)
./.venv/bin/python scripts/ops/build_site.py          # rebuild report site
bash scripts/ops/publish_site.sh                      # rebuild + push (Pages)
./.venv/bin/python scripts/ops/hourly_scan.py --mode draft   # one pass, draft only
```

## Hard rules

- **Never send real recruiter email to test.** Use `dry_run` / `draft` mode.
- **Never commit secrets** — no `google_client_secret.json`, tokens, `data/`, `logs/`.
- **Never kill/restart the shared Chrome** on `127.0.0.1:9222` (it is AutoApply's
  browser session). Open/close only our own tab.
- **Gmail transport**: browser over CDP (OAuth is currently unavailable).
- **Policy gate**: every send goes through `policy.decide()`; draft mode never sends.
- **Idempotency**: never double-send; check `send_ledger` before retrying.
- **No invented candidate facts**: answers come from `knowledge/` (verified).
- Consequential decisions (salary, offers, signing) escalate to the owner.

## Style

- Commit with a short imperative subject. Pre-commit runs the security check.
- Version bumps only per release — see `docs/RELEASE_PROCESS.md` (current `VERSION` = 1.0.0).
