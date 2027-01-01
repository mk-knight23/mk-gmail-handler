"""Shared test fixtures: temp database, real config, fake Gmail and Calendar.

The fakes implement exactly the surface the pipeline uses, so the whole
pipeline — classification, matching, policy, composition, send guards — is
exercised with zero network access and zero risk of sending real email.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import gmail_handler.config as _cfg_mod                            # noqa: E402
from gmail_handler.config import load_config                       # noqa: E402
from gmail_handler.db import init_db                               # noqa: E402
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


def _write_synthetic_pdf(path: Path, lines: list[str], *, min_bytes: int = 12000) -> None:
    """Write a valid minimal PDF readable by pypdf without touching real resumes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    stream_lines = ["BT", "/F1 11 Tf", "50 750 Td"]
    for idx, ln in enumerate(lines):
        esc = ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        if idx > 0:
            stream_lines.append("0 -14 Td")
        stream_lines.append(f"({esc}) Tj")
    stream_lines.append("ET")
    stream = "\n".join(stream_lines).encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >>\nstream\n".encode("latin-1") + stream + b"\nendstream\nendobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    buf.extend(f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1"))
    if len(buf) < min_bytes:
        pad = b"% synthetic fixture padding\n" * ((min_bytes - len(buf)) // 28 + 1)
        buf.extend(pad)
    path.write_bytes(bytes(buf))


def _seed_synthetic_inputs(root: Path) -> Path:
    """Create isolated config, KB, answer bank, verified resume text, and synthetic PDFs."""
    home = root / "home"
    home.mkdir(parents=True, exist_ok=True)
    inp = root / "inputs"
    resumes_dir = inp / "resumes"
    (resumes_dir / "ai").mkdir(parents=True, exist_ok=True)
    (resumes_dir / "client").mkdir(parents=True, exist_ok=True)
    (resumes_dir / "support").mkdir(parents=True, exist_ok=True)

    ai_classic = resumes_dir / "ai" / "Kazi_Musharraf_AI_Classic.pdf"
    _write_synthetic_pdf(ai_classic, [
        "KAZI MUSHARRAF - AI Systems Engineer",
        "Experience: 3+ years building Python, FastAPI, TypeScript, Next.js, LangGraph, RAG and LLM agent pipelines.",
        "Remote ready across global timezones. Portfolio and GitHub verified in private profile.",
    ] * 12)
    _write_synthetic_pdf(resumes_dir / "ai" / "Kazi_Musharraf_AI_Visual.pdf", [
        "KAZI MUSHARRAF - Visual AI Profile",
        "Experience: 3+ years in Python, LangGraph, and multi-agent AI engineering.",
    ] * 12)
    _write_synthetic_pdf(resumes_dir / "client" / "Kazi_Musharraf_Client_Classic.pdf", [
        "KAZI MUSHARRAF - AI Automation Consultant",
        "Experience: 3+ years delivering client AI automation, workflows, and integration systems.",
    ] * 12)
    _write_synthetic_pdf(resumes_dir / "support" / "Kazi_Musharraf_Support_Classic.pdf", [
        "KAZI MUSHARRAF - Remote Technical Support Specialist",
        "Experience: 3+ years in technical troubleshooting, customer success, and operations.",
    ] * 12)

    profile = {
        "fullName": "Kazi Musharraf",
        "firstName": "Kazi",
        "lastName": "Musharraf",
        "email": "candidate@example.invalid",
        "phone": "+910000000000",
        "city": "Pune",
        "country": "India",
        "location": "Pune, India",
        "workPreference": "remote",
        "github": "https://github.com/mk-knight23",
        "linkedin": "https://www.linkedin.com/in/kazi-musharraf/",
        "website": "https://mkazi.live/",
        "yearsOfExperience": "3",
        "currentTitle": "AI Engineer",
        "summary": "AI Engineer with 3+ years of production Python, FastAPI, LangGraph, and full-stack experience.",
        "resumePath": "resumes/ai/Kazi_Musharraf_AI_Classic.pdf",
        "resumeVariants": {
            "ai": "resumes/ai/Kazi_Musharraf_AI_Classic.pdf",
            "client": "resumes/client/Kazi_Musharraf_Client_Classic.pdf",
            "support": "resumes/support/Kazi_Musharraf_Support_Classic.pdf",
        },
    }
    answers = {
        "Years of Python experience?": "3+ years building production Python backends and LLM tooling.",
        "Years of AI agent / LangGraph experience?": "3+ years designing LangGraph, RAG, and multi-agent workflows.",
        "What is your notice period?": "Immediate / 2 weeks.",
        "Are you authorized to work in the US?": "No",
        "Will you now or in the future require sponsorship for employment visa?": "Yes",
        "What is your expected salary?": "Open to discussing compensation aligned with scope after mutual fit.",
    }
    verified_text = (
        "KAZI MUSHARRAF\nAI Engineer & Systems Architect\n"
        + ("Production Python, FastAPI, TypeScript, Next.js, LangGraph, RAG, PostgreSQL, Docker.\n" * 20)
    )
    (inp / "profile.json").write_text(json.dumps(profile), encoding="utf-8")
    (inp / "answers.json").write_text(json.dumps(answers), encoding="utf-8")
    (inp / "resume_ai_verified.txt").write_text(verified_text, encoding="utf-8")

    raw = yaml.safe_load((ROOT / "config.example.yaml").read_text(encoding="utf-8")) or {}
    raw["account"] = {"email": "candidate@example.invalid", "display_name": "Kazi Musharraf", "timezone": "Asia/Kolkata"}
    raw["paths"] = {
        "autoapply_dir": str(inp),
        "ledger": str(inp / "nonexistent_applications.csv"),
        "profile_json": str(inp / "profile.json"),
        "answers_json": str(inp / "answers.json"),
        "resume_dir": str(resumes_dir),
        "resume_verified_text": str(inp / "resume_ai_verified.txt"),
        "db": str(root / "test.db"),
        "logs": str(root / "logs"),
    }
    raw.setdefault("safety", {})["stop_file"] = str(root / "STOP")
    raw["notifications"] = {"macos_banner": False, "log_file": str(root / "logs" / "notif.log")}
    cfg_file = root / "config.yaml"
    cfg_file.write_text(yaml.safe_dump(raw), encoding="utf-8")
    return cfg_file


# ------------------------------------------------------------------ fixtures
@pytest.fixture(autouse=True)
def _isolate_env(tmp_path, monkeypatch):
    cfg_file = _seed_synthetic_inputs(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("MK_HANDLER_CONFIG", str(cfg_file))
    _cfg_mod._cached = None
    yield
    _cfg_mod._cached = None


@pytest.fixture
def cfg(tmp_path):
    return load_config(tmp_path / "config.yaml", reload=True)


@pytest.fixture
def conn(cfg):
    c = init_db(cfg.db_path)
    yield c
    c.close()


@pytest.fixture
def kb(cfg):
    return KnowledgeBase(cfg.profile_json_path, cfg.answers_json_path,
                         cfg.resume_verified_path)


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
    yr = datetime.now(tz).year
    return (datetime(yr, 12, 16, 14, 0, tzinfo=tz),
            datetime(yr, 12, 16, 15, 0, tzinfo=tz))
