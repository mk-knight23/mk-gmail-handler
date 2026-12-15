# MK Gmail Handler — one-word entry points
PY := ./.venv/bin/python

.PHONY: help check test simulate dry dashboard sweep replies resumes labels sec jobs install-hooks

help:
	@echo "make check      readiness report"
	@echo "make test       173 tests (no network, no real email)"
	@echo "make simulate   full offline dry run"
	@echo "make dry        hourly scan, plan only"
	@echo "make dashboard  serve http://127.0.0.1:8787"
	@echo "make sweep      full inbox sweep"
	@echo "make replies    send queued replies"
	@echo "make resumes    rebuild ATS text + manifest"
	@echo "make labels     create/refresh label filters"
	@echo "make sec        security check"
	@echo "make install-hooks  enable the pre-commit secret check"

check:
	$(PY) mk_gmail_handler.py check

test:
	$(PY) -m pytest -q

simulate:
	$(PY) mk_gmail_handler.py simulate

dry:
	$(PY) scripts/ops/hourly_scan.py --dry

dashboard:
	$(PY) mk_gmail_handler.py dashboard

sweep:
	$(PY) scripts/ops/browser_inbox.py --fresh --max 1700 --pages 44 --out data/inbox_sweep.json

replies:
	$(PY) scripts/ops/send_pending_replies.py

resumes:
	$(PY) scripts/setup/build_resume_library.py

labels:
	$(PY) scripts/labels/make_label_filters.py

sec:
	bash scripts/security_check.sh

install-hooks:
	git config core.hooksPath .githooks
	chmod +x .githooks/pre-commit scripts/security_check.sh scripts/launchd.sh
	@echo "pre-commit security hook enabled"
