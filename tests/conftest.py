"""Shared test fixtures: temp database, real config, fake Gmail and Calendar.

The fakes implement exactly the surface the pipeline uses, so the whole
pipeline — classification, matching, policy, composition, send guards — is
exercised with zero network access and zero risk of sending real email.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from gmail_handler.config import load_config                       # noqa: E402
from gmail_handler.db import init_db, kv_set                       # noqa: E402
from gmail_handler.google.gmail import InboundMessage              # noqa: E402
from gmail_handler.knowledge import KnowledgeBase                  # noqa: E402
from gmail_handler.matching import norm_company                    # noqa: E402

FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "emails" / "cases.json").read_text())


# --------------------------------------------------------------------- fakes
class FakeGmail:
    def __init__(self, messages: dict[str, InboundMessage] | None = None):
        self.messages = messages or {}
        self.labels: dict[str, str] = {}
        self.sent: list[dict] = []
        self.drafts: list[dict] = []
        self.modified: list[tuple] = []
        self.fail_send = False
        self.fail_get = False
        self.fail_draft = False

    # reading
    def list_messages(self, query: str, max_results: int = 50):
        return list(self.messages)[:max_results]

    def get_message(self, mid: str) -> InboundMessage:
        if self.fail_get:
            raise RuntimeError("Gmail API 500 Internal Error")
        return self.messages[mid]

    # labels
    def ensure_label(self, name: str) -> str:
        if name not in self.labels:
            self.labels[name] = f"Label_{len(self.labels) + 1}"
        return self.labels[name]

    def modify_labels(self, mid, add=None, remove=None):
        self.modified.append((mid, tuple(add or ()), tuple(remove or ())))

    # writing
    def send(self, **kw):
        if self.fail_send:
            raise RuntimeError("Gmail API 503 backend error")
        self.sent.append(kw)
        return {"id": f"sent_{len(self.sent)}", "threadId": kw.get("thread_id")}

    def create_draft(self, **kw):
        if self.fail_draft:
            raise RuntimeError("Gmail draft API failure")
        self.drafts.append(kw)
        return {"id": f"draft_{len(self.drafts)}", "message": {"threadId": kw.get("thread_id")}}


class FakeCalendar:
    def __init__(self, busy: list[tuple[datetime, datetime]] | None = None):
        self.busy = busy or []
        self.created: list[dict] = []
        self.fail = False

    def has_conflict(self, start, end):
        if self.fail:
            raise RuntimeError("Calendar API failure")
        return any(start < b_end and end > b_start for b_start, b_end in self.busy)

    def busy_intervals(self, a, b):
        return list(self.busy)

    def list_events(self, a, b):
        return []

    def find_by_tag(self, thread_id, window_days=365):
        return None

    def create_interview_event(self, **kw):
        self.created.append(kw)
        return {"status": "created", "id": f"evt_{len(self.created)}"}


class RecordingNotifier:
    def __init__(self):
        self.calls: list[tuple] = []

    def __call__(self, title, message, detail=None):
        self.calls.append((title, message, detail or {}))


# ------------------------------------------------------------------ fixtures
@pytest.fixture
def cfg(tmp_path):
    c = load_config(reload=True)
    c.raw.setdefault("paths", {})["db"] = str(tmp_path / "test.db")
    c.raw.setdefault("mode", {})["default"] = "draft"
    c.raw["notifications"] = {"macos_banner": False,
                              "log_file": str(tmp_path / "notif.log")}
    c.ensure_dirs()
    return c


@pytest.fixture
def conn(cfg):
    c = init_db(cfg.db_path)
    yield c
    c.close()


@pytest.fixture
def kb():
    c = load_config(reload=True)
    return KnowledgeBase(c.profile_json_path, c.answers_json_path,
                         c.resume_verified_path)


@pytest.fixture
def seeded_apps(conn):
    """A small, controlled application set for matching tests."""
    rows = [
        ("stripe", "AI Engineer", "submitted"),
        ("anthropic", "AI Outcomes Manager", "submitted"),
        ("databricks", "Machine Learning Engineer", "submitted"),
        ("vercel", "AI Solutions Engineer", "submitted"),
        ("figma", "Software Engineer - AI Product", "submitted"),
    ]
    now = 1_760_000_000.0
    for i, (company, title, status) in enumerate(rows, start=1):
        conn.execute(
            """INSERT INTO applications
               (row_hash, applied_at, platform, job_id, title, company, company_norm,
                url, status, reason, application_id, imported_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (f"hash{i}", "2026-12-01T10:00:00", "ats", f"job{i}", title, company.title(),
             norm_company(company), f"https://boards.greenhouse.io/{company}/jobs/{i}",
             status, "", "", now),
        )
    return rows


def make_message(fixture: dict, mid: str | None = None) -> InboundMessage:
    return InboundMessage(
        id=mid or fixture["name"],
        thread_id=f"thread-{fixture['name']}",
        rfc_message_id=f"<{fixture['name']}@mail.example>",
        from_addr=fixture["from"],
        from_name=fixture.get("from_name", ""),
        reply_to=fixture.get("reply_to", ""),
        to_addr="teachdeepseek@gmail.com",
        subject=fixture["subject"],
        received_at=1_765_000_000.0,
        snippet=fixture["body"][:80],
        body_text=fixture["body"],
        label_ids=["INBOX", "UNREAD"],
        attachments=[{"filename": "offer.pdf", "mime_type": "application/pdf",
                      "size": 1000, "attachment_id": "att1"}]
        if fixture.get("has_attachment") else [],
        is_auto_submitted=fixture.get("auto_submitted", False),
    )


@pytest.fixture
def fixtures():
    return {f["name"]: f for f in FIXTURES}


@pytest.fixture
def all_fixtures():
    return FIXTURES


@pytest.fixture
def busy_slot():
    tz = ZoneInfo("Asia/Kolkata")
    return (datetime(2026, 12, 16, 14, 0, tzinfo=tz),
            datetime(2026, 12, 16, 15, 0, tzinfo=tz))
