"""Categorise the whole mailbox into operational sections.

Sections are what the operator actually needs to act on — not raw classifier
labels. Everything is derived from the captured snapshot; nothing is inferred.
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from gmail_handler.classify import classify            # noqa: E402
from gmail_handler.reply_targeting import is_robot     # noqa: E402

SNAP = ROOT / "data" / "inbox_now.json"
OUT = ROOT / "data" / "sections.json"

REJECT = [r"\bunfortunately\b", r"\bnot (been )?(selected|moving forward)\b",
          r"\bdecided (not )?to (proceed|move forward|pursue|move ahead)\b",
          r"\bother (candidates|applicants)\b", r"\bwill not be moving\b",
          r"\bthey('ve| have) (chosen|decided)\b", r"\bno longer under consideration\b"]
ELIGIBILITY = [r"clearance|top secret|us citizen|citizenship|export control",
               r"work from europe|ukraine|must reside|residents only|onsite only"]
ASSESSMENT = [r"coding challenge|technical assessment|hackerrank|codility|take[- ]home|"
              r"coding test|eligible for an ai interview"]
INTERVIEW = [r"\binterview\b|schedule an interview|non[- ]disclosure"]

BUCKETS = [
    ("1. Live opportunities", "Interview stage, scheduling or NDA — act on these"),
    ("2. Human recruiter contact", "A real person is talking to you"),
    ("3. Assessments & AI interviews", "Tests / one-way interviews to complete"),
    ("4. Rejections", "Closed — feedback recorded"),
    ("5. Eligibility blocks", "Clearance / citizenship / location — not winnable"),
    ("6. Application acknowledgements", "Machine receipts — no action"),
    ("7. Job-board alerts & spam", "Noise"),
    ("8. Account / admin mail", "OTPs, EEO surveys, platform notices"),
]


def bucket_for(subject: str, body: str, email: str, category: str,
               robot: bool) -> str:
    blob = f"{subject} {body}".lower()
    if re.search(r"verification code|security code|eeo survey|one[- ]time", blob):
        return "8. Account / admin mail"
    if any(re.search(p, blob) for p in REJECT):
        return "4. Rejections"
    if any(re.search(p, blob) for p in ELIGIBILITY):
        return "5. Eligibility blocks"
    if not robot:
        if any(re.search(p, blob) for p in INTERVIEW):
            return "1. Live opportunities"
        if any(re.search(p, blob) for p in ASSESSMENT):
            return "3. Assessments & AI interviews"
        if category in ("recruiter_interest", "positive_response", "job_description",
                        "request_resume", "technical_screening", "salary_expectation"):
            return "2. Human recruiter contact"
        if category == "application_acknowledgement":
            return "6. Application acknowledgements"
        return "2. Human recruiter contact"
    if category == "interview_invitation" or any(re.search(p, blob) for p in INTERVIEW):
        return "1. Live opportunities"
    if any(re.search(p, blob) for p in ASSESSMENT):
        return "3. Assessments & AI interviews"
    if category in ("spam", "status_update"):
        return "7. Job-board alerts & spam"
    if category == "application_acknowledgement":
        return "6. Application acknowledgements"
    return "7. Job-board alerts & spam"


def main() -> int:
    rows = json.loads(SNAP.read_text())["rows"]
    out = collections.OrderedDict((b[0], {"blurb": b[1], "items": []}) for b in BUCKETS)

    for r in rows:
        email = r.get("email", "") or ""
        subject = r.get("subject", "") or ""
        body = r.get("snippet", "") or ""
        robot, why = is_robot(email)
        c = classify(subject=subject, body=body, from_addr=email)
        b = bucket_for(subject, body, email, c.category, robot)
        out[b]["items"].append({
            "date": r.get("date", ""), "email": email,
            "name": r.get("name", ""), "subject": subject,
            "snippet": body[:220], "category": c.category,
            "robot": robot, "why_robot": why,
        })

    summary = []
    for name, data in out.items():
        summary.append({"section": name, "blurb": data["blurb"],
                        "count": len(data["items"]), "items": data["items"]})
    OUT.write_text(json.dumps({"total": len(rows), "sections": summary}, indent=2))

    print(f"TOTAL MAILS: {len(rows)}\n")
    for s in summary:
        print(f"{s['count']:5d}  {s['section']}")
        print(f"        {s['blurb']}")
    print(f"\nwrote {OUT.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
