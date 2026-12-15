"""Structured facts pulled out of recruiter mail.

Recruiters constantly mention four things: a pay rate, a location, a work
mode (remote / hybrid / on-site) and a deadline.  Extracting them lets the
agent answer "what's the rate?" honestly (escalate), and lets it react to
on-site roles without being asked ("I work remotely — happy to discuss").

Pure regex, no LLM: fast, auditable, testable.
"""

from __future__ import annotations

import re

# $120/hour · $60–$120/hr · $150,000-$180,000 · £500 per day · €90k
_RATE_RE = re.compile(
    r"(?P<cur>[$£€])"
    r"\s?(?P<lo>\d[\d,]*(?:\.\d+)?)"
    r"(?:\s?(?:-|–|—|to)\s?(?:[$£€])?\s?(?P<hi>\d[\d,]*(?:\.\d+)?))?"
    r"\s?(?P<unit>k\b|/hr|/hour|per hour|/h\b|/day|per day|/month|per month|/year|per year|annum|a year)?",
    re.I,
)

_WORK_MODE_RE = {
    "remote": re.compile(r"\b(fully\s+remote|remote[- ]first|remote\s+position|remote\s+role|work\s+from\s+home|wfh|remote)\b", re.I),
    "hybrid": re.compile(r"\bhybrid\b", re.I),
    "onsite": re.compile(r"\b(on[- ]?site|in[- ]office|in[- ]person|in\s+office)\b", re.I),
}

# "Location: Austin, TX" · "based in London" · "headquartered in Berlin, Germany"
_LOCATION_RE = re.compile(
    r"(?:location|based\s+in|located\s+in|office\s+in|headquartered\s+in)\s*[:\-]?\s*"
    r"(?P<loc>[A-Z][\w.'-]+(?:\s+[A-Z][\w.'-]+)*(?:,\s*[A-Z]{2,})?)",
    re.I,
)

_TZ_RE = re.compile(r"\b(?:[A-Z]{2,4}\s*\(?\s*UTC[+-]\d{1,2}(?::\d{2})?\)?|UTC[+-]\d{1,2})", re.I)

# "deadline: 2026-12-20" · "due Friday" · "complete the assessment by 2026-12-20"
_DEADLINE_RE = re.compile(
    r"\b(?:deadline|due|by|before)\b\s*[:\-]?\s*"
    r"(?P<when>[A-Za-z0-9][\w ,/-]{2,32})",
    re.I,
)


def _clean_rate(m: re.Match) -> dict:
    lo = m.group("lo").replace(",", "")
    hi = m.group("hi").replace(",", "") if m.group("hi") else None
    unit = (m.group("unit") or "").strip().lower().rstrip(".")
    cur = m.group("cur")
    unit_map = {"/hr": "hour", "/hour": "hour", "per hour": "hour", "/h": "hour",
                "/day": "day", "per day": "day", "/month": "month", "per month": "month",
                "/year": "year", "per year": "year", "annum": "year", "a year": "year",
                "k": "k"}
    unit = unit_map.get(unit, unit) or None
    text = m.group(0).strip()
    return {"text": text, "currency": cur, "low": lo, "high": hi, "unit": unit}


def extract_facts(text: str) -> dict:
    """Return {'rate','location','work_mode','timezone','deadline'} (None when absent)."""
    t = text or ""
    facts: dict = {"rate": None, "location": None, "work_mode": None,
                   "timezone": None, "deadline": None}

    m = _RATE_RE.search(t)
    if m and (m.group("unit") or int(float(m.group("lo").replace(",", ""))) >= 1000):
        # Require a unit or a big number so "$5" isn't mistaken for a rate.
        facts["rate"] = _clean_rate(m)

    for mode, rx in _WORK_MODE_RE.items():
        if rx.search(t):
            facts["work_mode"] = mode
            break

    m = _LOCATION_RE.search(t)
    if m:
        facts["location"] = m.group("loc").strip(" ,.-")

    m = _TZ_RE.search(t)
    if m:
        facts["timezone"] = m.group(0).strip()

    m = _DEADLINE_RE.search(t)
    if m and re.search(r"\d", m.group("when")):
        facts["deadline"] = m.group("when").strip(" .;,")

    return facts


def remote_note(facts: dict) -> str:
    """A polite line when a role is on-site/hybrid — never a flat refusal."""
    mode = (facts or {}).get("work_mode")
    if mode == "onsite":
        return ("I work remotely (IST) — happy to discuss how that fits your "
                "team's on-site expectations.")
    if mode == "hybrid":
        return "I work remotely (IST) — happy to discuss how the hybrid rhythm would work."
    return ""
