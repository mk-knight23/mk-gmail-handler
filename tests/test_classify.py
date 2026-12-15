"""Classification tests — every fixture must land in its expected category."""

from __future__ import annotations

import pytest

from gmail_handler.classify import classify, classify_fixture, detect_injection, is_free_mail

from conftest import FIXTURES


@pytest.mark.parametrize("case", [f["name"] for f in FIXTURES])
def test_fixture_categories(case, fixtures):
    f = fixtures[case]
    result = classify_fixture(f)
    assert result.category == f["expect_category"], (
        f"{case}: got {result.category} ({result.confidence:.2f}) "
        f"expected {f['expect_category']}\n{result.rationale}\n{result.scores}"
    )


def test_injection_flagged(fixtures):
    f = fixtures["15_prompt_injection"]
    assert detect_injection(f["body"]) is True
    result = classify_fixture(f)
    assert result.injection is True
    assert result.confidence <= 0.9


def test_confidence_in_range(fixtures):
    for name, f in fixtures.items():
        r = classify_fixture(f)
        assert 0.0 <= r.confidence <= 1.0, name


def test_suspicious_has_signals(fixtures):
    r = classify_fixture(fixtures["14_suspicious"])
    assert r.category == "suspicious"
    assert "payment_or_fee" in r.suspicious_signals
    assert r.confidence >= 0.6


def test_free_mail_detection():
    assert is_free_mail("someone@gmail.com")
    assert not is_free_mail("talent@stripe.com")


def test_thread_context_disambiguates():
    # A bare affirmative is meaningless alone, but clear inside a scheduling thread.
    bare = classify(subject="Re: call", body="Tuesday works for me, thanks.",
                    from_addr="talent@stripe.com")
    assert bare.category != "interview_confirmation"

    contextual = classify(subject="Re: call", body="Tuesday works for me, thanks.",
                          from_addr="talent@stripe.com",
                          thread_context=["interview_scheduling"])
    assert contextual.category == "interview_confirmation"


def test_empty_message_is_other():
    r = classify(subject="", body="", from_addr="x@y.com")
    assert r.category == "other"


def test_rationale_is_explainable(fixtures):
    r = classify_fixture(fixtures["12_offer"])
    assert r.rationale
    assert r.scores


def test_offer_beats_generic_interview_signals(fixtures):
    r = classify_fixture(fixtures["12_offer"])
    assert r.category == "offer"
    assert r.scores["offer"] > r.scores.get("interview_invitation", 0)
