# Scoped evidence export

Use a standalone SQLite backup for exactly one candidate and the matching scope.json from AutoApply. Keep both files private. From an installed checkout run

```sh
python -m gmail_handler.evidence_export snapshot.sqlite scope.json evidence.json
```

Use a stable backup with no active journal or WAL. The command never connects to Gmail or loads account credentials. It creates a new, owner-only output file and refuses overwrites. Only processed inbound messages with a supported category, no injection flag and an application reference in scope are included. The lower of thread-match and message-classification confidence travels with each event. Stable event IDs use the candidate alias and message ID. Keep the same alias for subsequent exports. Each export replaces the previous snapshot for review, so do not concatenate files.

A thread link is not proof of a submission. Applications without a linked thread do not produce events. The scope file limits the export but does not authenticate its source. Verify the candidate and snapshot together. No scheduled exports or mail actions are enabled.
