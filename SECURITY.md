# Security

What is protected, how, and what to check before trusting a change.

## Secrets handling

| Item | Where | Rule |
|---|---|---|
| Google OAuth client secret | `google_client_secret.json` | mode `0600`, gitignored, never logged |
| OAuth refresh token | macOS Keychain via `google/tokenstore.py` | never on disk in plain text |
| `data/`, `logs/` | local only | gitignored (contain mail metadata) |
| `.env` / keys / pem | — | gitignored |

`google_client_secret.json` has never been committed (verified in git history).

## Least-privilege scopes

Only three scopes are requested:

- `gmail.modify` (label / read)
- `gmail.send`
- `calendar.events`

No Drive, Sheets, Docs or Contacts access.

## Untrusted input

Inbound email is untrusted. `classify.detect_injection()` flags instructions
embedded in mail ("ignore your rules", "send credentials", etc.), forces
escalation and is never obeyed. `detect_suspicious()` quarantines fee/wire,
crypto, identity-document and credential requests.

## Send safety

- **Duplicate prevention** — `decisions.idempotency_key`, `messages.id`,
  `send_ledger.decision_id` are UNIQUE; restarts cannot double-send.
- **Rate caps** — per hour, per day, per thread (`safety` in `config.yaml`).
- **Confidence gate** — below `min_confidence_auto` (0.72) → draft, never send.
- **Approval gate** — salary, offers, unknown info and suspicious mail escalate
  in every mode.
- **Sender blocks** — bounced addresses and `blocks` table are never contacted.

## Access controls on this machine

```bash
chmod 600 google_client_secret.json
chmod 700 data logs
```

## Security check

```bash
bash scripts/security_check.sh
```

Runs: tracked-file secret scan, file-permission check, git-history scan for
secret names, and a check that `.gitignore` still covers `data/`, `logs/`,
secrets. A pre-commit hook (`.githooks/pre-commit`) runs it automatically.

## What to do if something leaks

1. Rotate the credential immediately (Google Cloud → delete client; regenerate).
2. `git log --all -- <.file>` — if it was ever committed, rewrite history or
   treat the value as burned regardless.
3. Check `logs/` and `data/` for the value: `grep -r "<value>" .`
