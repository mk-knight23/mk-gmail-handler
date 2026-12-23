import json
import pytest
from gmail_handler.db import init_db
from gmail_handler.evidence_export import export


def test_scoped_snapshot(tmp_path):
    path = tmp_path / "snapshot.db"
    db = init_db(path)
    scope = dict(candidate="a" * 32, references=["b" * 32])
    for i, ref in enumerate(["b" * 32, "c" * 32], 1):
        db.execute(
            "INSERT INTO applications(id,row_hash,imported_at) VALUES(?,?,1)", (i, ref)
        )
        db.execute(
            "INSERT INTO threads(id,application_id,first_seen,match_confidence) VALUES(?,?,1,.93)",
            (str(i), i),
        )
    for i, (thread, direction, flag, kind) in enumerate(
        [
            ("1", "in", 0, "application_acknowledgement"),
            ("1", "out", 0, "offer"),
            ("2", "in", 0, "offer"),
            ("1", "in", 1, "rejection"),
            ("1", "in", 0, "spam"),
            ("1", "in", 0, "interview_invitation"),
        ]
    ):
        db.execute(
            """INSERT INTO messages(id,thread_id,direction,injection_flag,category,confidence,
                   received_at,processed_at,body_text) VALUES(?,?,?,?,?,?,1700000000,1,'private')""",
            (f"secret-{i}", thread, direction, flag, kind, 0.97 if i == 0 else 0.6),
        )
    db.commit()
    db.close()
    before = path.read_bytes()
    result = export(path, scope)
    assert result == export(path, scope)
    assert path.read_bytes() == before
    assert [(e["kind"], e["confidence"]) for e in result["events"]] == [
        ("confirmation", 0.93),
        ("interview", 0.6),
    ]
    assert all(s not in json.dumps(result) for s in ("private", "secret", "c" * 32))
    with pytest.raises(ValueError):
        export(path, dict(scope, references=[]))
    (tmp_path / "snapshot.db-wal").touch()
    with pytest.raises(ValueError):
        export(path, scope)
