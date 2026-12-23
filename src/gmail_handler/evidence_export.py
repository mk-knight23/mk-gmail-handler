"""Export minimal evidence from an offline single-candidate Handler snapshot."""

import argparse
from contextlib import closing
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3

KINDS = {
    "application_acknowledgement": "confirmation",
    "recruiter_interest": "recruiter_reply",
    "positive_response": "recruiter_reply",
    "interview_invitation": "interview",
    "interview_confirmation": "interview",
    "assessment_invitation": "assessment",
    "offer": "offer",
    "rejection": "rejection",
}
QUERY = """
SELECT m.id, m.category, m.received_at, m.confidence, t.match_confidence, a.row_hash
FROM messages m JOIN threads t ON t.id=m.thread_id
JOIN applications a ON a.id=t.application_id
WHERE m.direction='in' AND m.injection_flag=0 AND m.processed_at IS NOT NULL
ORDER BY m.received_at, m.id
"""


def export(snapshot: Path, scope: dict) -> dict:
    if (
        not isinstance(scope, dict)
        or set(scope) != {"candidate", "references"}
        or not isinstance(scope["references"], list)
    ):
        raise ValueError("Expected a candidate scope")
    candidate = scope["candidate"]
    if not all(
        isinstance(v, str) and re.fullmatch("[0-9a-f]{32}", v)
        for v in [candidate, *scope["references"]]
    ):
        raise ValueError("Invalid scope reference")
    allowed = set(scope["references"])
    if not allowed or len(allowed) != len(scope["references"]):
        raise ValueError("Empty or ambiguous scope")
    snapshot = snapshot.resolve(strict=True)
    if any(Path(str(snapshot) + suffix).exists() for suffix in ("-wal", "-journal")):
        raise ValueError("Use a standalone SQLite backup")
    events = []
    with closing(
        sqlite3.connect(snapshot.as_uri() + "?mode=ro&immutable=1", uri=True)
    ) as conn:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA trusted_schema=OFF")
        for mid, category, received, classification, match, ref in conn.execute(QUERY):
            if not mid or ref not in allowed or category not in KINDS:
                continue
            if (
                not isinstance(received, (int, float))
                or not 0 < received < 253402300799
            ):
                continue
            confidence = min(
                s if isinstance(s, (int, float)) and 0 <= s <= 1 else 0
                for s in (classification, match)
            )
            event_id = hashlib.sha256(f"{candidate}|{mid}".encode()).hexdigest()[:32]
            events.append(
                dict(
                    candidate=candidate,
                    event_id=event_id,
                    row_hash=ref,
                    kind=KINDS[category],
                    occurred_at=datetime.fromtimestamp(received, UTC).isoformat(),
                    confidence=confidence,
                )
            )
    return {"schema": "evidence.v1", "events": events}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("snapshot", "scope", "output"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    try:
        result = export(
            args.snapshot, json.loads(args.scope.read_text(encoding="utf-8"))
        )
        with os.fdopen(
            os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
        ) as stream:
            json.dump(result, stream, indent=2)
        print(f"Exported {len(result['events'])} events")
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
