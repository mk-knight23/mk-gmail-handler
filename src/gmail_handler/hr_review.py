"""Read-only HR Outreach contact review. No message or scheduler actions."""

import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from .followup import threads_due
from .reply_targeting import is_robot
from .threads import normalise_subject

ADDRESS = re.compile(r"[^@\s<>]+@[^@\s<>]+\.[A-Za-z]{2,}")
OPT_OUT = re.compile(
    r"\b(?:do not (?:email|contact|message|follow up)|stop (?:contacting|emailing)|"
    r"remove me|not interested|unsubscribe|position (?:is |has been )?(?:closed|filled))\b",
    re.IGNORECASE,
)
POLICY = {
    "followup.exclude_categories": [
        "rejection",
        "offer",
        "spam",
        "suspicious",
        "application_acknowledgement",
    ]
}


def review(
    hr: sqlite3.Connection | None,
    handler: sqlite3.Connection,
    now: float | None = None,
    *,
    policy: dict | None = None,
) -> dict:
    settings = {**POLICY, **(policy or {})}
    settings["followup.exclude_categories"] = sorted(
        set(POLICY["followup.exclude_categories"])
        | set(settings["followup.exclude_categories"])
    )
    if not settings.get("followup.enabled", True):
        return {"review": [], "holds": {"disabled": 1}}
    contacts = {}
    sent = {}
    for address, subject, stamp in handler.execute(
        "SELECT to_addr,subject,sent_at FROM send_ledger WHERE gmail_message_id IS NOT NULL AND gmail_message_id!=''"
    ):
        key = ((address or "").strip().lower(), normalise_subject(subject or ""))
        sent[key] = max(stamp, sent.get(key, 0))
    if hr is not None:
        for address, status, bad in hr.execute("""SELECT c.email,c.status,EXISTS(
            SELECT 1 FROM email_logs l WHERE l.contact_id=c.id AND l.status IN ('bounced','failed','pending'))
            FROM contacts c"""):
            key = (address or "").strip().lower()
            if ADDRESS.fullmatch(key):
                contacts[key] = (
                    key not in contacts and status == "contacted" and not bad
                )
    blocked = {
        str(row[0]).strip().lower()
        for row in handler.execute("SELECT value FROM blocks")
    }
    counts = Counter()
    tasks = []
    used = set()
    for thread in sorted(
        threads_due(handler, settings, now=now), key=lambda t: str(t["id"])
    ):
        tid = thread["id"]
        addresses = {
            str(row[0]).lower().strip()
            for row in handler.execute(
                "SELECT DISTINCT from_addr FROM messages WHERE thread_id=? AND direction='in'",
                (tid,),
            )
        }
        if (
            len(addresses) != 1
            or not thread["last_outbound"]
            or (thread["match_confidence"] or 0) < 0.9
        ):
            counts["review_only"] += 1
            continue
        address = addresses.pop()
        domain = address.partition("@")[2]
        if (
            not ADDRESS.fullmatch(address)
            or is_robot(address)[0]
            or (hr is not None and not contacts.get(address))
            or (
                hr is None
                and sent.get((address, normalise_subject(thread["subject"] or "")), 0)
                < thread["last_outbound"]
            )
            or blocked.intersection({address, domain, str(tid).lower()})
            or re.search(r"no[-_.]?reply|mailer-daemon", address)
        ):
            counts["suppressed"] += 1
            continue
        pending = handler.execute(
            """SELECT 1 FROM followups f JOIN threads t ON f.thread_id=t.id
               WHERE t.application_id=? AND coalesce(f.status,'') NOT IN ('cancelled','sent','completed')
               UNION ALL SELECT 1 FROM decisions WHERE thread_id=?
               AND status IN ('pending','draft','drafted','queued','approved','sending')""",
            (thread["application_id"], tid),
        ).fetchone()
        if pending:
            counts["existing_task"] += 1
            continue
        if any(
            OPT_OUT.search(" ".join(str(v or "") for v in msg))
            for msg in handler.execute(
                "SELECT subject,snippet,body_text FROM messages WHERE lower(trim(from_addr))=? AND direction='in'",
                (address,),
            )
        ):
            counts["opt_out"] += 1
            continue
        if handler.execute(
            "SELECT 1 FROM messages WHERE lower(trim(from_addr))=? AND direction='in' AND (received_at>=? OR injection_flag=1 OR category IN ('offer','rejection','suspicious','spam'))",
            (address, thread["last_outbound"]),
        ).fetchone():
            counts["inbound_hold"] += 1
            continue
        row = handler.execute(
            "SELECT row_hash FROM applications WHERE id=? AND status='submitted'",
            (thread["application_id"],),
        ).fetchone()
        if not row or not row[0] or row[0] in used or address in used:
            counts["duplicate_or_unconfirmed"] += 1
            continue
        used.update((address, row[0]))
        attempt = (thread["followups_sent"] or 0) + 1
        interval = (
            "followup.first_after_hours" if attempt == 1 else "followup.min_gap_hours"
        )
        due = thread["last_outbound"] + 3600 * float(settings.get(interval, 96))
        tasks.append(
            {
                "application_ref": row[0],
                "task_id": hashlib.sha256(f"{row[0]}:{attempt}".encode()).hexdigest()[
                    :32
                ],
                "due_utc": datetime.fromtimestamp(due, UTC).isoformat(),
                "attempt": attempt,
                "preview": (
                    "Hello, I’m following up on my application. Is there an update on next steps? "
                    "Thank you for your time."
                    if attempt == 1
                    else "Hello, is this position still open? Thank you for considering my application."
                ),
                "requires_review": True,
                "thread_ref": hashlib.sha256(str(tid).encode()).hexdigest()[:32],
                "action": "review_existing_thread",
            }
        )
    return {"review": tasks, "holds": dict(counts)}


def snapshot(path: Path) -> sqlite3.Connection:
    path = path.resolve(strict=True)
    if any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-journal")):
        raise ValueError("Use standalone SQLite backups")
    db = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA trusted_schema=OFF")
    return db


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "hr", type=Path, nargs="?", help="Optional HR Outreach snapshot"
    )
    parser.add_argument("--config", type=Path, help="Handler YAML with followup timing")
    parser.add_argument("handler", type=Path)
    args = parser.parse_args()
    try:
        from contextlib import nullcontext

        import yaml

        timing = {}
        if args.config:
            raw_cfg = yaml.safe_load(args.config.read_text()) or {}
            cfg = raw_cfg.get("followup") or {}
            if not isinstance(cfg, dict):
                raise ValueError("Invalid followup config section")
            timing = {"followup." + k: v for k, v in cfg.items()}
        source = closing(snapshot(args.hr)) if args.hr else nullcontext(None)
        with source as hr, closing(snapshot(args.handler)) as handler:
            print(json.dumps(review(hr, handler, policy=timing), indent=2))
    except (ValueError, sqlite3.Error, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
