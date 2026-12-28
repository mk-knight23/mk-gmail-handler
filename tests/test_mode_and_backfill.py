"""Mode governance (draft override cap) and contact backfill tests."""

from __future__ import annotations

import importlib.util
import sys
import time
from pathlib import Path

from gmail_handler.db import init_db
from gmail_handler.matching import norm_company


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hourly = _load("hourly_scan", ROOT / "scripts" / "ops" / "hourly_scan.py")
backfill_mod = _load("backfill_contacts", ROOT / "scripts" / "ops" / "backfill_contacts.py")


# ------------------------------------------------------------- mode governance
def test_mode_cap_draft_override_downgrades_send():
    assert hourly.apply_mode_cap("send", "draft") == "draft"


def test_mode_cap_allows_send_without_draft_override():
    assert hourly.apply_mode_cap("send", "send") == "send"
    assert hourly.apply_mode_cap("send", None) == "send"
    assert hourly.apply_mode_cap("draft", "draft") == "draft"


def test_hourly_tick_does_not_force_send_mode():
    tick = Path("/Users/mkazi/.hermes/profiles/mk-autoapply/scripts/gmail_hourly_tick.py")
    if not tick.exists():
        return
    src = tick.read_text(encoding="utf-8")
    assert '"--mode"' not in src and "'--mode'" not in src


# ------------------------------------------------------------------- backfill
def _seed(conn):
    now = 1_760_000_000.0
    conn.execute(
        """INSERT INTO applications
           (row_hash, applied_at, platform, job_id, title, company, company_norm,
            url, status, reason, application_id, imported_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        ("h1", "2026-12-01T10:00:00", "ats", "job1", "AI Engineer",
         "Acme Robotics", norm_company("Acme Robotics"),
         "https://boards.greenhouse.io/acmerobotics/jobs/1", "submitted",
         "", "", now),
    )
    conn.execute(
        """INSERT INTO threads (id, subject, first_seen, status)
           VALUES (?,?,?,'open')""",
        ("t1", "Interview invitation — Acme Robotics", now),
    )
    conn.execute(
        """INSERT INTO messages
           (id, thread_id, direction, from_addr, from_name, subject,
            received_at, snippet)
           VALUES (?,?,?,?,?,?,?,?)""",
        ("m1", "t1", "in", "recruit@acmerobotics.com", "Dana Recruiter",
         "Interview invitation — Acme Robotics",
         now, "We'd love to schedule an interview at Acme Robotics."),
    )
    conn.commit()


def test_backfill_dry_run_makes_no_writes():
    conn = init_db(":memory:")
    _seed(conn)
    stats = backfill_mod.backfill(conn, apply=False)
    assert stats["messages"] == 1
    assert stats["matched"] == 1
    assert stats["companies"] == 1
    assert stats["recruiters"] == 1
    assert stats["threads_linked"] == 1
    assert conn.execute("SELECT count(*) FROM companies").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM recruiters").fetchone()[0] == 0
    assert conn.execute("SELECT company_id FROM threads WHERE id='t1'").fetchone()[0] is None


def test_backfill_apply_populates_company_recruiter_thread():
    conn = init_db(":memory:")
    _seed(conn)
    stats = backfill_mod.backfill(conn, apply=True)
    assert stats["matched"] == 1
    assert stats["companies"] == 1
    assert stats["recruiters"] == 1
    assert stats["threads_linked"] == 1

    company_id = conn.execute("SELECT id FROM companies").fetchone()[0]
    rec = conn.execute(
        "SELECT company_id, domain FROM recruiters WHERE email='recruit@acmerobotics.com'"
    ).fetchone()
    assert rec is not None
    assert rec["company_id"] == company_id
    assert rec["domain"] == "acmerobotics.com"
    thread_company = conn.execute(
        "SELECT company_id FROM threads WHERE id='t1'").fetchone()[0]
    assert thread_company == company_id
