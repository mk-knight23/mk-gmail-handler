"""Read-only HR Outreach contact review. No message or scheduler actions."""

import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3

from .followup import threads_due

ADDRESS = re.compile(r"[^@\s<>]+@[^@\s<>]+\.[A-Za-z]{2,}")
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
    hr: sqlite3.Connection, handler: sqlite3.Connection, now: float | None = None
) -> dict:
    contacts = {}
    for address, status, bad in hr.execute("""SELECT c.email,c.status,EXISTS(
        SELECT 1 FROM email_logs l WHERE l.contact_id=c.id AND l.status IN ('bounced','failed','pending'))
        FROM contacts c"""):
        key = (address or "").strip().lower()
        if ADDRESS.fullmatch(key):
            contacts[key] = key not in contacts and status == "contacted" and not bad
    blocked = {
        str(row[0]).strip().lower()
        for row in handler.execute("SELECT value FROM blocks")
    }
    counts = Counter()
    tasks = []
    used = set()
    for thread in threads_due(handler, POLICY, now=now):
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
            not contacts.get(address)
            or blocked.intersection({address, domain, str(tid).lower()})
            or re.search(r"no[-_.]?reply|mailer-daemon", address)
        ):
            counts["suppressed"] += 1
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
        if not row or row[0] in used or address in used:
            counts["duplicate_or_unconfirmed"] += 1
            continue
        used.update((address, row[0]))
        tasks.append(
            dict(
                application_ref=row[0],
                thread_ref=hashlib.sha256(str(tid).encode()).hexdigest()[:32],
                action="review_existing_thread",
            )
        )
    return dict(review=tasks, holds=dict(counts))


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
    parser.add_argument("hr", type=Path)
    parser.add_argument("handler", type=Path)
    args = parser.parse_args()
    try:
        with (
            closing(snapshot(args.hr)) as hr,
            closing(snapshot(args.handler)) as handler,
        ):
            print(json.dumps(review(hr, handler), indent=2))
    except (ValueError, sqlite3.Error, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
