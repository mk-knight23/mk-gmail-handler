"""Application matching tests, including against the real AutoApply ledger."""

from __future__ import annotations

import pytest

from gmail_handler.matching import (_candidate_company_strings, import_ledger,
                              match_message, norm_company)


def test_norm_company_strips_suffixes():
    assert norm_company("Stripe, Inc.") == "stripe"
    assert norm_company("ANTHROPIC") == "anthropic"
    assert norm_company("Acme (India) Pvt Ltd") == "acme"


def test_sender_domain_candidate():
    cands = _candidate_company_strings("hello", "body", "talent@stripe.com", "Priya")
    values = " ".join(c for c, _ in cands).lower()
    assert "stripe" in values


def test_ats_url_slug_candidate():
    cands = _candidate_company_strings(
        "Interview", "see https://boards.greenhouse.io/anthropic/jobs/123",
        "no-reply@greenhouse-mail.io", "Anthropic Recruiting")
    values = " ".join(c for c, _ in cands).lower()
    assert "anthropic" in values


def test_match_by_sender_domain(conn, seeded_apps):
    m = match_message(conn, "Quick question", "Are you interested?",
                      "talent@stripe.com", "Priya Raman")
    assert m.matched
    assert m.company.lower() == "stripe"
    assert m.confidence >= 0.9


def test_match_by_ats_url_when_sender_is_ats(conn, seeded_apps):
    m = match_message(
        conn, "Interview invitation",
        "Your interview: https://boards.greenhouse.io/anthropic/jobs/5471361008",
        "no-reply@greenhouse-mail.io", "Anthropic Recruiting")
    assert m.matched
    assert m.company.lower() == "anthropic"


def test_no_match_returns_unmatched(conn, seeded_apps):
    m = match_message(conn, "Hi", "Generic message", "someone@nowhere.io", "Nobody")
    assert not m.matched
    assert m.confidence == 0.0


def test_ambiguous_company_flags(conn, seeded_apps):
    # Two roles at the same company, no distinguishing title in the email.
    conn.execute(
        """INSERT INTO applications
           (row_hash, applied_at, platform, job_id, title, company, company_norm,
            url, status, reason, application_id, imported_at)
           VALUES ('h99','2026-12-02T10:00:00','ats','j99',
                   'Senior AI Engineer','Stripe','stripe','u','submitted','',?,1)""",
        ("",),
    )
    m = match_message(conn, "Hello", "We'd like to talk about your application.",
                      "talent@stripe.com", "Priya")
    assert m.matched
    assert m.ambiguous is True


def test_real_ledger_import(conn, cfg):
    if not cfg.ledger_path.exists():
        pytest.skip("AutoApply ledger not present")
    res = import_ledger(conn, cfg.ledger_path)
    assert res["ok"]
    total = conn.execute("SELECT COUNT(*) c FROM applications").fetchone()["c"]
    submitted = conn.execute(
        "SELECT COUNT(*) c FROM applications WHERE status='submitted'"
    ).fetchone()["c"]
    assert total > 10_000, f"expected a large ledger, got {total}"
    assert submitted > 1_000, f"expected many submissions, got {submitted}"


def test_real_ledger_import_is_idempotent(conn, cfg):
    if not cfg.ledger_path.exists():
        pytest.skip("AutoApply ledger not present")
    first = import_ledger(conn, cfg.ledger_path)
    before = conn.execute("SELECT COUNT(*) c FROM applications").fetchone()["c"]
    second = import_ledger(conn, cfg.ledger_path)
    after = conn.execute("SELECT COUNT(*) c FROM applications").fetchone()["c"]
    assert first["inserted"] > 0
    assert before == after
    assert second["inserted"] == 0


def test_real_ledger_matches_a_known_company(conn, cfg):
    if not cfg.ledger_path.exists():
        pytest.skip("AutoApply ledger not present")
    import_ledger(conn, cfg.ledger_path)
    row = conn.execute(
        "SELECT company FROM applications WHERE status='submitted' "
        "AND company IS NOT NULL AND company != '' LIMIT 1").fetchone()
    company = row["company"]
    m = match_message(conn, f"Interview for {company} role",
                      f"We'd like to speak with you about your {company} application.",
                      "careers@example-corp.com", company)
    assert m.matched, f"failed to match known ledger company {company!r}"
