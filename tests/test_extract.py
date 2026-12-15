"""Structured facts + conversation stage + importance + html cleaning."""

from __future__ import annotations

from gmail_handler.extract import extract_facts, remote_note
from gmail_handler.textutil import html_to_text
from gmail_handler.threads import importance_for, stage_for


# ---------------------------------------------------------------- extraction
def test_extracts_hourly_rate():
    f = extract_facts("This is a contract role at $60-$120/hour.")
    assert f["rate"] and f["rate"]["currency"] == "$"
    assert f["rate"]["low"] == "60" and f["rate"]["high"] == "120"
    assert f["rate"]["unit"] == "hour"


def test_extracts_annual_salary():
    f = extract_facts("Base salary $150,000 - $180,000 per year plus equity")
    assert f["rate"] and f["rate"]["unit"] == "year"


def test_small_number_without_unit_is_not_a_rate():
    assert extract_facts("we have $5 lunch vouchers")["rate"] is None


def test_work_mode_remote_hybrid_onsite():
    assert extract_facts("This is a fully remote role")["work_mode"] == "remote"
    assert extract_facts("Hybrid, 3 days a week in the office")["work_mode"] == "hybrid"
    assert extract_facts("On-site in Austin, TX")["work_mode"] == "onsite"


def test_location_extraction():
    f = extract_facts("Location: Austin, TX. Great team.")
    assert f["location"] and "Austin" in f["location"]


def test_deadline_extraction():
    f = extract_facts("Please complete the assessment by 2026-12-20.")
    assert f["deadline"] and "2026-12-20" in f["deadline"]


def test_remote_note_for_onsite_roles_is_polite_not_a_refusal():
    note = remote_note({"work_mode": "onsite"})
    assert "remotely" in note and "happy to discuss" in note
    assert remote_note({"work_mode": "remote"}) == ""


# --------------------------------------------------------------------- stage
def test_stage_mapping():
    assert stage_for("offer") == "offer"
    assert stage_for("interview_invitation") == "interview"
    assert stage_for("recruiter_interest") == "screening"
    assert stage_for("rejection") == "closed"
    assert stage_for("application_acknowledgement") == "initial"
    assert stage_for("nonsense") == "initial"


def test_importance_orders_interview_above_acknowledgement():
    assert importance_for("interview_invitation", human=True) > importance_for("application_acknowledgement", human=True)
    assert importance_for("interview_invitation", human=True, awaiting=True) >= importance_for("interview_invitation", human=True)
    # automated mail is capped low even if "awaiting"
    assert importance_for("interview_invitation", human=False) <= 0.2


# ---------------------------------------------------------------- html clean
def test_html_to_text_strips_tags_and_scripts():
    raw = "<p>Hello <b>Kazi</b></p><script>alert(1)</script><style>x{}</style>"
    out = html_to_text(raw)
    assert "Hello" in out and "Kazi" in out
    assert "<" not in out and "alert" not in out


def test_html_to_text_passes_plain_text_through():
    assert html_to_text("plain text") == "plain text"
    assert html_to_text(None) == ""
