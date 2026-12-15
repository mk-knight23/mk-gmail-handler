"""Offline simulation.

Runs the complete pipeline over the email fixtures with in-memory Gmail and
Calendar stand-ins. This is how the system is verified before any credential
exists, and how a regression is reproduced afterwards. Nothing here can send
real mail: there is no network client in this module at all.
"""

from __future__ import annotations

import json
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import load_config, PROJECT_ROOT
from .db import init_db, kv_set
from .google.gmail import InboundMessage
from .knowledge import KnowledgeBase
from .matching import norm_company
from .pipeline import Processor

FIXTURES_PATH = PROJECT_ROOT / "tests" / "fixtures" / "emails" / "cases.json"
IST = ZoneInfo("Asia/Kolkata")

SAMPLE_APPLICATIONS = [
    ("stripe", "AI Engineer"),
    ("anthropic", "AI Outcomes Manager"),
    ("databricks", "Machine Learning Engineer"),
    ("vercel", "AI Solutions Engineer"),
    ("figma", "Software Engineer - AI Product"),
]


class SimGmail:
    def __init__(self, messages):
        self.messages = {m.id: m for m in messages}
        self.labels = {}
        self.sent = []
        self.drafts = []

    def list_messages(self, query, max_results=50):
        return list(self.messages)

    def get_message(self, mid):
        return self.messages[mid]

    def ensure_label(self, name):
        return self.labels.setdefault(name, f"L{len(self.labels)+1}")

    def modify_labels(self, mid, add=None, remove=None):
        return None

    def send(self, **kw):
        self.sent.append(kw)
        return {"id": f"sim_sent_{len(self.sent)}"}

    def create_draft(self, **kw):
        self.drafts.append(kw)
        return {"id": f"sim_draft_{len(self.drafts)}"}


class SimCalendar:
    def __init__(self, busy=None):
        self.busy = busy or []
        self.created = []

    def has_conflict(self, start, end):
        return any(start < b_end and end > b_start for b_start, b_end in self.busy)

    def busy_intervals(self, a, b):
        return list(self.busy)

    def list_events(self, a, b):
        return []

    def find_by_tag(self, tid, window_days=365):
        return None

    def create_interview_event(self, **kw):
        self.created.append(kw)
        return {"status": "created", "id": f"sim_evt_{len(self.created)}"}


def _msg_from_fixture(f: dict) -> InboundMessage:
    return InboundMessage(
        id=f["name"], thread_id=f"sim-{f['name']}",
        rfc_message_id=f"<{f['name']}@sim>",
        from_addr=f["from"], from_name=f.get("from_name", ""),
        reply_to="", to_addr="teachdeepseek@gmail.com",
        subject=f["subject"], received_at=1_765_000_000.0,
        snippet=f["body"][:80], body_text=f["body"],
        label_ids=["INBOX"], attachments=[],
        is_auto_submitted=False,
    )


def run_simulation(mode: str = "send", with_conflict: bool = True) -> dict:
    cfg = load_config(reload=True)
    kb = KnowledgeBase(cfg.profile_json_path, cfg.answers_json_path,
                       cfg.resume_verified_path)
    fixtures = json.loads(FIXTURES_PATH.read_text(encoding="utf-8"))

    tmpdir = Path(tempfile.mkdtemp(prefix="recruit-sim-"))
    conn = init_db(tmpdir / "sim.db")
    kv_set(conn, "mode_override", mode)

    now = 1_760_000_000.0
    for i, (company, title) in enumerate(SAMPLE_APPLICATIONS, 1):
        conn.execute(
            """INSERT INTO applications
               (row_hash, applied_at, platform, job_id, title, company, company_norm,
                url, status, reason, application_id, imported_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (f"sim{i}", "2026-12-01T10:00:00", "ats", f"j{i}", title,
             company.title(), norm_company(company), f"https://x/{company}", "submitted",
             "", "", now),
        )

    messages = [_msg_from_fixture(f) for f in fixtures]
    gmail = SimGmail(messages)

    # Honour fixtures that model an existing commitment, so the conflict path is
    # exercised rather than assumed.
    busy = []
    if with_conflict:
        busy.append((datetime(2026, 12, 16, 14, 0, tzinfo=IST),
                     datetime(2026, 12, 16, 15, 0, tzinfo=IST)))
    calendar = SimCalendar(busy)

    proc = Processor(conn, cfg, kb, gmail=gmail, calendar=calendar, notifier=None)
    results = []
    for msg in messages:
        try:
            r = proc.process_message(msg)
            results.append(r.to_dict())
        except Exception as exc:                            # noqa: BLE001
            results.append({"message_id": msg.id, "error": f"{type(exc).__name__}: {exc}"})

    # Second pass must be a complete no-op (idempotence proof).
    sent_before = len(gmail.sent) + len(gmail.drafts)
    for msg in messages:
        proc.process_message(msg)
    sent_after = len(gmail.sent) + len(gmail.drafts)

    summary = {
        "mode": mode,
        "fixtures": len(fixtures),
        "sent": len(gmail.sent),
        "drafted": len(gmail.drafts),
        "calendar_events": len(calendar.created),
        "second_pass_new_outputs": sent_after - sent_before,
        "results": results,
        "outbound_sample": [
            {"to": s["to_addr"], "subject": s["subject"],
             "body": s["body"][:700], "attachments": s.get("attachments") or []}
            for s in gmail.sent[:3]
        ],
    }
    conn.close()
    return summary
