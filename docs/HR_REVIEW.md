# Phase 6 HR Outreach review

Generate a private list of reminders for known, application-linked conversations. The report never sends, books, enriches contacts or writes to the source databases. Each task includes an opaque stable ID, the due time in UTC, attempt number and a local template preview. Always check the latest Sent and inbox activity before using a preview. No automated delivery is authorized by a task.

## Run

Use standalone SQLite backups from the same candidate, created with the SQLite backup API. Keep backups and reports in private storage. Pass the Handler config to use its timing rules. Without a config the historical pilot default is 96 hours. The project config uses 120 hours for the first reminder and 168 hours between reminders, up to two.

```sh
umask 077
PYTHONPATH=src .venv/bin/python -m gmail_handler.hr_review data/hr.sqlite data/handler.sqlite --config config.yaml
```

With an HR Outreach v2 backup, only unique contacted records are eligible. Failed, pending and bounced deliveries block review. If no HR database exists, omit the first path to use only Handler conversations with a matching recipient, normalized subject and Gmail Sent ID in its ledger. Do not use this fallback to bypass HR suppression data. Use the same inputs on each refresh and replace the previous report instead of appending it.

The review excludes opt-outs detected in local message text, automated senders, inbound responses, low-confidence links, closed or unconfirmed applications, pending tasks, and duplicate contacts or applications. Snippets and email aliases can hide evidence. A human must verify the full conversation. A missing reminder does not prove the recruiter replied.
