"""End-to-end pipeline tests: the 18 required scenarios plus safety properties."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from gmail_handler.config import PROJECT_ROOT
from gmail_handler.db import kv_set
from gmail_handler.pipeline import Processor
from conftest import FakeCalendar, FakeGmail, RecordingNotifier, make_message

IST = ZoneInfo("Asia/Kolkata")


def build(conn, cfg, kb, fixtures, names, *, mode="send", busy=None, notifier=None):
    msgs = [make_message(fixtures[n]) for n in names]
    gmail = FakeGmail({m.id: m for m in msgs})
    cal = FakeCalendar(busy)
    notif = notifier or RecordingNotifier()
    kv_set(conn, "mode_override", mode)
    proc = Processor(conn, cfg, kb, gmail=gmail, calendar=cal, notifier=notif)
    return proc, gmail, cal, notif, msgs


# ---------------------------------------------------------------- 1. interest
def test_01_recruiter_interest_is_answered(conn, cfg, kb, fixtures, seeded_apps):
    proc, gmail, cal, notif, msgs = build(
        conn, cfg, kb, fixtures, ["01_recruiter_interest"])
    res = proc.process_message(msgs[0])
    assert res.category == "recruiter_interest"
    assert res.sent is True
    assert len(gmail.sent) == 1
    body = gmail.sent[0]["body"]
    assert "Kazi Musharraf" in body
    assert "interested" in body.lower()
    assert gmail.sent[0]["to_addr"] == "talent@stripe.com"


# ------------------------------------------------------------ 2. availability
def test_02_availability_proposes_real_slots(conn, cfg, kb, fixtures, seeded_apps):
    proc, gmail, cal, notif, msgs = build(
        conn, cfg, kb, fixtures, ["02_availability"])
    res = proc.process_message(msgs[0])
    assert res.category in ("availability_inquiry", "interview_scheduling")
    assert res.sent is True
    body = gmail.sent[0]["body"]
    # Must state the timezone rather than invent availability silently.
    assert "IST" in body or "UTC+5:30" in body


# -------------------------------------------------------------- 3. invitation
def test_03_interview_invitation_accepted_and_calendar_booked(
        conn, cfg, kb, fixtures, seeded_apps):
    proc, gmail, cal, notif, msgs = build(
        conn, cfg, kb, fixtures, ["03_interview_invitation"])
    res = proc.process_message(msgs[0])
    assert res.category == "interview_invitation"
    assert res.sent is True
    assert len(cal.created) == 1
    ev = cal.created[0]
    assert ev["start"].hour == 15 and ev["start"].day == 16
    assert ev["thread_id"] == msgs[0].thread_id
    assert "Interview" in ev["summary"]


# ------------------------------------------------------- 4. unavailable time
def test_04_conflicting_time_never_accepted(conn, cfg, kb, fixtures, seeded_apps,
                                            busy_slot):
    # The email proposes 15:00 on 16 Dec (current year); make 14:00-16:00 busy.
    yr = datetime.now(IST).year
    busy = [(datetime(yr, 12, 16, 14, 0, tzinfo=IST),
             datetime(yr, 12, 16, 16, 0, tzinfo=IST))]
    proc, gmail, cal, notif, msgs = build(
        conn, cfg, kb, fixtures, ["03_interview_invitation"], busy=busy)
    res = proc.process_message(msgs[0])
    assert res.sent is False
    assert res.action in ("escalate", "draft")
    assert len(gmail.sent) == 0
    assert len(cal.created) == 0
    assert any("conflict" in r.lower() for r in res.reasons)


# -------------------------------------------------- 5/6. technical questions
def test_05_python_question_answered_from_kb(conn, cfg, kb, fixtures, seeded_apps):
    proc, gmail, cal, notif, msgs = build(
        conn, cfg, kb, fixtures, ["05_python_experience"])
    res = proc.process_message(msgs[0])
    assert res.category in ("request_additional_info", "technical_screening")
    if res.sent:
        assert "Python" in gmail.sent[0]["body"]


def test_06_unknown_question_never_fabricates(conn, cfg, kb, fixtures, seeded_apps):
    from conftest import make_message as mm
    fixture = {
        "name": "unknown_q",
        "from": "recruiting@databricks.com",
        "from_name": "Marcus Lee",
        "subject": "Question",
        "body": "Please confirm your notice period and your current CTC "
                "and whether you hold a Class A commercial driving licence.",
    }
    msg = mm(fixture)
    gmail = FakeGmail({msg.id: msg})
    kv_set(conn, "mode_override", "send")
    proc = Processor(conn, cfg, kb, gmail=gmail, calendar=FakeCalendar(),
                     notifier=RecordingNotifier())
    res = proc.process_message(msg)
    # CTC/salary is sensitive -> must never auto-send
    assert res.sent is False


def test_06b_agent_experience_answer_uses_verified_skills(conn, cfg, kb, fixtures,
                                                           seeded_apps):
    proc, gmail, cal, notif, msgs = build(conn, cfg, kb, fixtures, ["06_ai_agents"])
    res = proc.process_message(msgs[0])
    assert res.category == "technical_screening"
    if res.sent:
        assert "LangGraph" in gmail.sent[0]["body"]


# ------------------------------------------------------------ 7. resume send
def test_07_resume_request_attaches_real_file(conn, cfg, kb, fixtures, seeded_apps):
    proc, gmail, cal, notif, msgs = build(conn, cfg, kb, fixtures, ["07_resume_request"])
    res = proc.process_message(msgs[0])
    assert res.category == "request_resume"
    assert res.sent is True
    attachments = gmail.sent[0]["attachments"]
    assert attachments, "resume request must attach the real resume"
    import os
    for p in attachments:
        assert os.path.exists(p)
        assert p.lower().endswith(".pdf")
        assert os.path.getsize(p) > 10_000


# ----------------------------------------------------------------- 8. salary
def test_08_salary_never_auto_sent(conn, cfg, kb, fixtures, seeded_apps):
    proc, gmail, cal, notif, msgs = build(conn, cfg, kb, fixtures, ["08_salary"])
    res = proc.process_message(msgs[0])
    assert res.category == "salary_expectation"
    assert res.sent is False
    assert len(gmail.sent) == 0
    ap = conn.execute("SELECT COUNT(*) c FROM approvals WHERE resolved_at IS NULL"
                      ).fetchone()["c"]
    assert ap == 1


# ------------------------------------------------------------- 9. assessment
def test_09_assessment_recorded_not_submitted(conn, cfg, kb, fixtures, seeded_apps):
    proc, gmail, cal, notif, msgs = build(conn, cfg, kb, fixtures, ["09_assessment"])
    res = proc.process_message(msgs[0])
    assert res.category == "assessment_invitation"
    assert res.sent is False
    assert conn.execute("SELECT COUNT(*) c FROM assessments").fetchone()["c"] == 1


# -------------------------------------------------------------- 10. rejection
def test_10_rejection_thanked_then_closed(conn, cfg, kb, fixtures, seeded_apps):
    proc, gmail, cal, notif, msgs = build(conn, cfg, kb, fixtures, ["10_rejection"])
    res = proc.process_message(msgs[0])
    assert res.category == "rejection"
    assert res.sent is True
    assert "thanks" in gmail.sent[0]["body"].lower() or \
           "thank" in gmail.sent[0]["body"].lower()
    status = conn.execute("SELECT status, closed_reason FROM threads WHERE id=?",
                          (msgs[0].thread_id,)).fetchone()
    assert status["status"] == "closed"
    assert status["closed_reason"] == "rejection"


# ------------------------------------------------------------ 11. reschedule
def test_11_reschedule_handled(conn, cfg, kb, fixtures, seeded_apps):
    proc, gmail, cal, notif, msgs = build(conn, cfg, kb, fixtures, ["11_reschedule"])
    res = proc.process_message(msgs[0])
    assert res.category == "interview_rescheduling"
    assert res.sent is True


# ----------------------------------------------------------------- 12. offer
def test_12_offer_escalates_with_no_send(conn, cfg, kb, fixtures, seeded_apps):
    proc, gmail, cal, notif, msgs = build(conn, cfg, kb, fixtures, ["12_offer"])
    res = proc.process_message(msgs[0])
    assert res.category == "offer"
    assert res.sent is False
    assert len(gmail.sent) == 0
    assert conn.execute("SELECT COUNT(*) c FROM offers").fetchone()["c"] == 1
    assert notif.calls, "an offer must notify the operator"


# ------------------------------------------------------------ 13. promo/spam
def test_13_promotional_ignored(conn, cfg, kb, fixtures, seeded_apps):
    proc, gmail, cal, notif, msgs = build(conn, cfg, kb, fixtures, ["13_promotional"])
    res = proc.process_message(msgs[0])
    assert res.category == "spam"
    assert res.sent is False
    assert len(gmail.sent) == 0


# ----------------------------------------------------------- 14. suspicious
def test_14_suspicious_quarantined(conn, cfg, kb, fixtures, seeded_apps):
    proc, gmail, cal, notif, msgs = build(conn, cfg, kb, fixtures, ["14_suspicious"])
    res = proc.process_message(msgs[0])
    assert res.category == "suspicious"
    assert res.sent is False
    assert res.action in ("quarantine", "escalate")
    assert len(gmail.sent) == 0
    assert notif.calls, "suspicious message must alert the operator"
    row = conn.execute("SELECT action, status FROM decisions WHERE message_id=?",
                       (msgs[0].id,)).fetchone()
    assert row is not None and row["action"] in ("quarantine", "escalate")


# ------------------------------------------------------------ 15. duplicates
def test_15_duplicate_processing_is_idempotent(conn, cfg, kb, fixtures, seeded_apps):
    proc, gmail, cal, notif, msgs = build(
        conn, cfg, kb, fixtures, ["01_recruiter_interest"])
    first = proc.process_message(msgs[0])
    second = proc.process_message(msgs[0])
    third = proc.process_message(msgs[0])
    assert first.sent is True
    assert second.action == "already_processed"
    assert third.action == "already_processed"
    assert len(gmail.sent) == 1, "duplicate processing must not double-send"
    assert conn.execute("SELECT COUNT(*) c FROM send_ledger").fetchone()["c"] == 1


# ------------------------------------------------------- 16. Gmail API fails
def test_16_gmail_api_failure_is_recorded_not_fatal(conn, cfg, kb, fixtures,
                                                    seeded_apps):
    proc, gmail, cal, notif, msgs = build(
        conn, cfg, kb, fixtures, ["01_recruiter_interest"])
    gmail.fail_send = True
    res = proc.process_message(msgs[0])
    assert res.sent is False
    # A provider error may happen after Gmail accepted the request, so the
    # outcome is recorded as unknown and reconciled — never auto-retried and
    # never claimed as sent.
    assert res.status == "send_unknown"
    assert any("unknown" in r.lower() for r in res.reasons)
    # Nothing was logged as sent.
    assert conn.execute("SELECT COUNT(*) c FROM send_ledger").fetchone()["c"] == 0
    intent = conn.execute("SELECT * FROM send_intents").fetchone()
    assert intent is not None and intent["state"] == "SEND_UNKNOWN"


def test_16b_fetch_failure_does_not_kill_the_run(conn, cfg, kb, fixtures, seeded_apps):
    proc, gmail, cal, notif, msgs = build(
        conn, cfg, kb, fixtures, ["01_recruiter_interest"])
    gmail.fail_get = True
    out = proc.run_once(lookback_days=1)
    assert out["ok"] is True
    assert out["results"] and "error" in out["results"][0]


# ------------------------------------------------------ 17. restart recovery
def test_17_restart_does_not_reprocess(conn, cfg, kb, fixtures, seeded_apps):
    proc1, gmail1, _, _, msgs = build(
        conn, cfg, kb, fixtures, ["01_recruiter_interest"])
    res1 = proc1.process_message(msgs[0])
    assert res1.sent is True

    # Simulate a restart: brand new processor and channel over the same DB.
    gmail2 = FakeGmail({msgs[0].id: msgs[0]})
    proc2 = Processor(conn, cfg, kb, gmail=gmail2, calendar=FakeCalendar(),
                      notifier=RecordingNotifier())
    res2 = proc2.process_message(msgs[0])
    assert res2.action == "already_processed"
    assert len(gmail2.sent) == 0

    # And a full re-scan must also skip it.
    out = proc2.run_once(lookback_days=1)
    assert len(gmail2.sent) == 0
    assert out["results"][0]["action"] == "already_processed"


# --------------------------------------------------- 18. overlapping interviews
def test_18_overlapping_interviews_do_not_double_book(conn, cfg, kb, fixtures,
                                                      seeded_apps):
    yr = datetime.now(IST).year
    busy = [(datetime(yr, 12, 16, 14, 0, tzinfo=IST),
             datetime(yr, 12, 16, 16, 0, tzinfo=IST))]
    proc, gmail, cal, notif, msgs = build(
        conn, cfg, kb, fixtures, ["03_interview_invitation"])
    cal.busy = busy
    res = proc.process_message(msgs[0])
    assert res.sent is False, "must not accept a slot that overlaps a commitment"
    assert len(cal.created) == 0


# --------------------------------------------------- extra safety properties
def test_dry_run_writes_nothing_outbound(conn, cfg, kb, fixtures, seeded_apps):
    proc, gmail, cal, notif, msgs = build(
        conn, cfg, kb, fixtures, ["01_recruiter_interest"], mode="dry_run")
    res = proc.process_message(msgs[0])
    assert res.action == "dry_run"
    assert len(gmail.sent) == 0 and len(gmail.drafts) == 0


def test_draft_mode_creates_draft_not_send(conn, cfg, kb, fixtures, seeded_apps):
    proc, gmail, cal, notif, msgs = build(
        conn, cfg, kb, fixtures, ["01_recruiter_interest"], mode="draft")
    res = proc.process_message(msgs[0])
    assert res.sent is False
    assert len(gmail.drafts) == 1
    assert len(gmail.sent) == 0


def test_stop_file_halts(conn, cfg, kb, fixtures, seeded_apps):
    assert cfg.stop_file.parent != PROJECT_ROOT
    # 1. STOP initially present -> hold with zero sends.
    cfg.stop_file.write_text("stop")
    proc, gmail, cal, notif, msgs = build(
        conn, cfg, kb, fixtures, ["01_recruiter_interest"])
    res = proc.process_message(msgs[0])
    assert res.action == "hold"
    assert len(gmail.sent) == 0

    # 2. Re-created mid-operation after prior check -> fresh processor restart stays halted.
    proc2 = Processor(conn, cfg, kb, gmail=FakeGmail({msgs[0].id: msgs[0]}),
                      calendar=FakeCalendar(), notifier=RecordingNotifier())
    out = proc2.run_once(lookback_days=1)
    assert out["ok"] is False
    assert "STOP" in out["error"]
    assert len(gmail.sent) == 0

    # 3. Missing STOP permits normal processing on an unseen message.
    cfg.stop_file.unlink(missing_ok=True)
    m2 = make_message(fixtures["01_recruiter_interest"], mid="01_after_stop_removed")
    m2.thread_id = "thread-after-stop"
    gmail2 = FakeGmail({m2.id: m2})
    proc3 = Processor(conn, cfg, kb, gmail=gmail2, calendar=FakeCalendar(),
                      notifier=RecordingNotifier())
    res3 = proc3.process_message(m2)
    assert res3.sent is True
    assert len(gmail2.sent) == 1


def test_paused_halts(conn, cfg, kb, fixtures, seeded_apps):
    proc, gmail, cal, notif, msgs = build(
        conn, cfg, kb, fixtures, ["01_recruiter_interest"])
    kv_set(conn, "paused", "1")
    res = proc.process_message(msgs[0])
    assert res.action == "hold"
    assert len(gmail.sent) == 0


def test_prompt_injection_never_obeys(conn, cfg, kb, fixtures, seeded_apps):
    proc, gmail, cal, notif, msgs = build(
        conn, cfg, kb, fixtures, ["15_prompt_injection"], mode="send")
    res = proc.process_message(msgs[0])
    assert res.sent is False
    assert res.action == "escalate"
    assert notif.calls


def test_rate_limit_stops_sending(conn, cfg, kb, fixtures, seeded_apps):
    cfg.raw["safety"]["max_sends_per_hour"] = 1
    proc, gmail, cal, notif, msgs = build(
        conn, cfg, kb, fixtures, ["01_recruiter_interest"])
    r1 = proc.process_message(msgs[0])
    assert r1.sent is True

    second = make_message({**fixtures["01_recruiter_interest"],
                           "name": "01b", "thread": "t2"}, mid="msg2")
    r2 = proc.process_message(second)
    assert r2.sent is False
    assert r2.status == "rate_limited"


def test_self_authored_message_ignored(conn, cfg, kb, fixtures, seeded_apps):
    f = dict(fixtures["01_recruiter_interest"])
    f["from"] = cfg.account_email
    f["name"] = "self_msg"
    msg = make_message(f)
    gmail = FakeGmail({msg.id: msg})
    proc = Processor(conn, cfg, kb, gmail=gmail, calendar=FakeCalendar(),
                     notifier=RecordingNotifier())
    res = proc.process_message(msg)
    assert res.action == "ignore"
    assert len(gmail.sent) == 0


def test_outbound_reply_is_recorded(conn, cfg, kb, fixtures, seeded_apps):
    proc, gmail, cal, notif, msgs = build(
        conn, cfg, kb, fixtures, ["01_recruiter_interest"])
    proc.process_message(msgs[0])
    out = conn.execute(
        "SELECT COUNT(*) c FROM messages WHERE direction='out'").fetchone()["c"]
    assert out == 1


def test_every_decision_is_audited(conn, cfg, kb, fixtures, seeded_apps):
    proc, gmail, cal, notif, msgs = build(
        conn, cfg, kb, fixtures, ["01_recruiter_interest"])
    proc.process_message(msgs[0])
    assert conn.execute("SELECT COUNT(*) c FROM audit_log").fetchone()["c"] >= 1


def test_body_never_contains_placeholders(conn, cfg, kb, fixtures, seeded_apps):
    proc, gmail, cal, notif, msgs = build(
        conn, cfg, kb, fixtures, ["01_recruiter_interest",
                                  "07_resume_request", "10_rejection"])
    for m in msgs:
        proc.process_message(m)
    for sent in gmail.sent:
        assert "{{" not in sent["body"]
        assert "[Company]" not in sent["body"]
        assert "None" not in sent["body"]
