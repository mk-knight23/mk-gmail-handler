"""Knowledge base tests — the anti-fabrication contract."""

from __future__ import annotations

from gmail_handler.knowledge import APPROVED, UNKNOWN, VERIFIED


def test_identity_is_verified(kb):
    a = kb.fact("identity")
    assert a.provenance == VERIFIED
    assert "Kazi Musharraf" in a.value


def test_resume_text_loaded(kb):
    assert len(kb.resume_text) > 1000
    assert "KAZI MUSHARRAF" in kb.resume_text.upper()


def test_experience_years_present(kb):
    a = kb.fact("experience_years")
    assert a.usable
    assert "3" in a.value


def test_sponsorship_answer_is_approved_not_invented(kb):
    a = kb.fact("sponsorship")
    assert a.provenance == APPROVED
    assert a.usable


def test_salary_flagged_for_approval(kb):
    a = kb.fact("salary")
    assert a.usable
    assert "approval" in a.note.lower()


def test_unknown_question_returns_unknown(kb):
    a = kb.answer_question(
        "Do you hold a valid Class A commercial driving licence for heavy vehicles?")
    assert a.provenance == UNKNOWN
    assert a.value is None
    assert not a.usable


def test_python_question_answered_from_verified_kb(kb):
    a = kb.answer_question("What is your experience with Python?")
    assert a.usable
    assert a.provenance in (VERIFIED, APPROVED)
    assert "Python" in a.value


def test_notice_period_from_answer_bank(kb):
    a = kb.answer_question("What is your notice period?")
    assert a.usable
    assert a.provenance == APPROVED


def test_intent_detection():
    kb_intents = [
        ("tell me about yourself", "identity"),
        ("how many years of experience do you have", "experience_years"),
        ("what is your notice period", "notice_period"),
        ("are you authorized to work in the us", "sponsorship"),
    ]
    from gmail_handler.knowledge import KnowledgeBase  # noqa: F401
    from gmail_handler.config import load_config
    c = load_config(reload=True)
    kb = KnowledgeBase(c.profile_json_path, c.answers_json_path, c.resume_verified_path)
    for text, expected in kb_intents:
        intents = kb.detect_intents(text)
        assert expected in intents, f"{text!r} -> {intents}"


def test_no_fact_has_empty_value(kb):
    for key, a in kb.facts().items():
        assert a.value, key
        assert a.provenance in (VERIFIED, APPROVED), key
        assert a.source, key


def test_as_dict_export(kb):
    d = kb.as_dict()
    assert "identity" in d
    assert d["identity"]["provenance"] == VERIFIED
