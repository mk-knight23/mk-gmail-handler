"""Deep analysis of the captured inbox: structure, rejection census, commonality.

Produces a structured dataset (CSV/JSON) plus headline statistics used by the
HTML report. Every number here is computed from the captured snapshot; nothing
is estimated.
"""
from __future__ import annotations

import collections
import csv
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from gmail_handler.classify import classify          # noqa: E402
from gmail_handler.config import load_config          # noqa: E402
from gmail_handler.db import init_db                  # noqa: E402
from gmail_handler.matching import match_message      # noqa: E402

SNAP = ROOT / "data" / "inbox_analyzed.json"
OUT_JSON = ROOT / "data" / "analysis.json"
OUT_CSV = ROOT / "data" / "inbox_structured.csv"
OUT_REJ = ROOT / "data" / "rejections.csv"

# ---------------------------------------------------------------- platform map
PLATFORM_MAP = [
    (r"greenhouse", "Greenhouse"),
    (r"ziprecruiter", "ZipRecruiter"),
    (r"workable", "Workable"),
    (r"smartrecruiters", "SmartRecruiters"),
    (r"wellfound|angel\.co", "Wellfound"),
    (r"ashbyhq", "Ashby"),
    (r"lever\.co", "Lever"),
    (r"breezy", "Breezy HR"),
    (r"bamboohr", "BambooHR"),
    (r"applicant-tracking", "ApplicantPro"),
    (r"paylocity", "Paylocity"),
    (r"icims", "iCIMS"),
    (r"manatal", "Manatal"),
    (r"crelate", "Crelate"),
    (r"apploi", "Apploi"),
    (r"workwolf", "Workwolf"),
    (r"acquiretm", "AcquireTM"),
    (r"myworkday|workday", "Workday"),
    (r"successfactors|sapsf", "SAP SuccessFactors"),
    (r"taleo", "Taleo"),
    (r"jobvite", "Jobvite"),
    (r"recruitee", "Recruitee"),
    (r"hackerrank", "HackerRank"),
    (r"hirevue", "HireVue"),
    (r"fountain", "Fountain"),
    (r"randstad", "Randstad"),
    (r"ихire|ihire", "iHire"),
    (r"zoominfo", "ZoomInfo (direct)"),
    (r"glassbox", "Glassbox (direct)"),
    (r"sertiscorp", "Sertis (direct)"),
    (r"cloudflare", "Cloudflare (direct)"),
    (r"figma", "Figma (direct)"),
    (r"iovance", "Iovance (direct)"),
    (r"sendbird", "Sendbird (direct)"),
    (r"coinroutes", "CoinRoutes (direct)"),
    (r"engine\.com", "Engine (direct)"),
    (r"deepseek", "DeepSeek (direct)"),
    (r"google\.com", "Google (direct)"),
    (r"turing", "Turing"),
    (r"upwork", "Upwork"),
    (r"linkedin", "LinkedIn"),
    (r"indeed", "Indeed"),
]

REJECTION_PATTERNS = [
    r"\bunfortunately\b",
    r"\bnot (been )?(selected|shortlisted|moving forward)\b",
    r"\bdecided (not )?to (proceed|move forward|pursue|move ahead)\b",
    r"\bmov(e|ing) forward with other\b",
    r"\bother (candidates|applicants)\b",
    r"\bnot a (good )?fit\b",
    r"\bposition has been (filled|closed)\b",
    r"\bregret\b",
    r"\bwill not be moving\b",
    r"\bnot to proceed\b",
    r"\bunsuccessful\b",
    r"\bno longer under consideration\b",
    r"\bpursue other applicants\b",
    r"\bwe (have )?decided\b.*\b(candidate|other|not)\b",
    r"\bthey('ve| have) (chosen|decided)\b",
    r"\bchosen to not\b",
]

REASON_THEMES = [
    ("Clearance / citizenship required",
     r"clearance|top secret|us citizen|citizenship|export control|itar|gc ead|\busc\b"),
    ("Experience or skills mismatch",
     r"experience (does not|doesn't) match|not match this position's requirements|"
     r"qualifications against|your background|skills (don't|do not) align|"
     r"not aligned|does not align"),
    ("Other candidates / volume",
     r"other candidates|another candidate|many qualified|more closely|"
     r"high volume|strong pool|more qualified|few candidates"),
    ("Role filled or closed",
     r"position has been filled|role (is )?closed|no longer open|been filled"),
    ("Internship / level mismatch",
     r"\bintern(ship)?\b|unpaid|entry.level|junior role"),
    ("Location / remote restriction",
     r"remote - us|must reside|located in the us|onsite only|hybrid"),
]

STOP = set("""the a an and or of to in for on at is are was were be been being with your you
our we i me my this that it as by from have has had will would can could should may might
if not no so than then there their they them he she his her its about into over after before
kazi""".split())


def platform_of(email: str, name: str = "") -> str:
    blob = f"{email} {name}".lower()
    for pat, label in PLATFORM_MAP:
        if re.search(pat, blob):
            return label
    dom = email.split("@")[-1] if "@" in email else email
    return f"Other ({dom})" if dom else "Unknown"


def parse_date(s: str):
    m = re.search(r"(\d{1,2}) (\w{3}) (\d{4})", s or "")
    if not m:
        return None
    try:
        return datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%d %b %Y").date()
    except ValueError:
        return None


def find_reason(blob: str) -> str:
    """Return the sentence carrying the rejection, plus its theme."""
    blob = re.sub(r"^[\s\-–]+", "", blob or "")
    sentences = re.split(r"(?<=[.!?])\s+", blob)
    for s in sentences:
        if any(re.search(p, s, re.I) for p in REJECTION_PATTERNS):
            return s.strip()[:300]
    return blob[:200].strip()


def theme_of(text: str) -> str:
    for label, pat in REASON_THEMES:
        if re.search(pat, text, re.I):
            return label
    return "Generic / templated (no specific reason)"


def main() -> int:
    cfg = load_config(reload=True)
    conn = init_db(cfg.db_path)
    rows = json.loads(SNAP.read_text())["rows"]

    # ---------------------------------------------------------- enrich rows
    for r in rows:
        r["_platform"] = platform_of(r.get("email", ""), r.get("name", ""))
        r["_date"] = parse_date(r.get("date", ""))
        c = classify(subject=r["subject"], body=r.get("snippet", ""),
                     from_addr=r.get("email", ""))
        r["_cat"] = c.category
        m = match_message(conn, r["subject"], r.get("snippet", ""),
                          r.get("email", ""), r.get("name", ""))
        r["_company"] = m.company
        r["_role"] = m.title
        r["_matched"] = m.matched

        blob = f"{r['subject']} {r.get('snippet') or ''}"
        r["_rejected"] = any(re.search(p, blob, re.I) for p in REJECTION_PATTERNS)
        if r["_rejected"]:
            r["_reason"] = find_reason(blob)
            r["_theme"] = theme_of(blob)

    rejections = [r for r in rows if r["_rejected"]]
    interviews = [r for r in rows if r["_cat"] == "interview_invitation"]
    acks = [r for r in rows if r["_cat"] == "application_acknowledgement"]

    # ------------------------------------------------------ commonality scan
    body_all = [(r["subject"] or "") + " " + (r.get("snippet") or "") for r in rows]
    low_all = [b.lower() for b in body_all]

    def coverage(pattern: str) -> dict:
        hits = sum(1 for b in low_all if re.search(pattern, b, re.I))
        return {"pattern": pattern, "count": hits,
                "pct": round(100 * hits / max(len(rows), 1), 1)}

    common = {
        "contains his first name": coverage(r"\bkazi\b"),
        "contains 'thank you'": coverage(r"\bthank you\b"),
        "contains 'application'": coverage(r"\bapplication"),
        "mentions the role/position": coverage(r"\b(role|position)\b"),
        "says 'we will be in touch' style": coverage(
            r"in touch|hear (back )?from us|next steps|keep you (posted|updated)"),
        "has an unsubscribe/opt-out": coverage(r"unsubscribe|opt.?out|manage (your )?preferences"),
        "cites reviewing experience": coverage(
            r"review(ed|ing)? (your )?(experience|application|qualifications|background)"),
        "mentions team": coverage(r"\bteam\b"),
        "states a decision": coverage(r"decided|decision|won't be|will not be"),
    }

    # n-grams over snippets
    def grams(text: str, n: int):
        toks = [t for t in re.findall(r"[a-z']+", text.lower()) if len(t) > 2 and t not in STOP]
        return [" ".join(toks[i:i + n]) for i in range(len(toks) - n + 1)]

    uni = collections.Counter()
    bi = collections.Counter()
    tri = collections.Counter()
    for b in low_all:
        uni.update(t for t in re.findall(r"[a-z']+", b) if len(t) > 3 and t not in STOP)
        bi.update(grams(b, 2))
        tri.update(grams(b, 3))

    subjects = collections.Counter()
    for r in rows:
        s = (r["subject"] or "").lower()
        s = re.sub(r"\"[^\"]*\"", '"<role>"', s)
        s = re.sub(r"\bto [a-z0-9 .\-&]{3,40}$", "to <company>", s)
        subjects[s.strip()[:60]] += 1

    platform_counts = collections.Counter(r["_platform"] for r in rows)
    theme_counts = collections.Counter(r["_theme"] for r in rejections)
    company_counts = collections.Counter(
        r["_company"] for r in rows if r["_company"])
    cat_counts = collections.Counter(r["_cat"] for r in rows)
    by_day = collections.Counter(
        r["_date"].isoformat() for r in rows if r["_date"])

    analysis = {
        "totals": {
            "messages": len(rows),
            "unread": sum(1 for r in rows if r["unread"]),
            "matched_to_application": sum(1 for r in rows if r["_matched"]),
            "date_min": min((r["_date"] for r in rows if r["_date"]), default=None),
            "date_max": max((r["_date"] for r in rows if r["_date"]), default=None),
        },
        "categories": dict(cat_counts),
        "rejections": {
            "count": len(rejections),
            "themes": dict(theme_counts),
            "rows": [
                {"company": r["_company"], "role": r["_role"],
                 "from": r["email"], "date": str(r["_date"]),
                 "subject": r["subject"], "theme": r["_theme"],
                 "reason": r["_reason"], "platform": r["_platform"]}
                for r in sorted(rejections, key=lambda x: (str(x["_date"]), x["email"]))
            ],
        },
        "interviews": {"count": len(interviews),
                       "rows": [{"company": r["_company"], "subject": r["subject"],
                                 "from": r["email"], "date": str(r["_date"])}
                                for r in interviews]},
        "acknowledgements": {"count": len(acks)},
        "platforms": dict(platform_counts.most_common()),
        "commonality": common,
        "top_unigrams": dict(uni.most_common(25)),
        "top_bigrams": dict(bi.most_common(25)),
        "top_trigrams": dict(tri.most_common(20)),
        "top_subject_patterns": dict(subjects.most_common(15)),
        "top_companies": dict(company_counts.most_common(15)),
        "by_day": dict(sorted(by_day.items())),
    }

    # ----------------------------------------------------------- write files
    with OUT_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "from", "platform", "company_matched", "role_matched",
                    "category", "rejected", "rejection_theme", "rejection_reason",
                    "unread", "subject"])
        for r in rows:
            w.writerow([r["_date"], r["email"], r["_platform"], r["_company"] or "",
                        r["_role"] or "", r["_cat"], "yes" if r["_rejected"] else "",
                        r.get("_theme", ""), r.get("_reason", ""),
                        "yes" if r["unread"] else "no", r["subject"]])

    with OUT_REJ.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "company", "role", "from", "platform", "theme", "reason"])
        for r in sorted(rejections, key=lambda x: str(x["_date"])):
            w.writerow([r["_date"], r["_company"] or "", r["_role"] or "", r["email"],
                        r["_platform"], r["_theme"], r["_reason"]])

    def _ser(o):
        return str(o)

    OUT_JSON.write_text(json.dumps(analysis, indent=2, default=_ser))

    # --------------------------------------------------------------- report
    print(f"messages            : {analysis['totals']['messages']}")
    print(f"matched to ledger   : {analysis['totals']['matched_to_application']}")
    print(f"rejections          : {analysis['rejections']['count']}")
    print(f"interview messages  : {analysis['interviews']['count']}")
    print(f"acknowledgements    : {analysis['acknowledgements']['count']}")
    print()
    print("rejection themes:")
    for k, v in theme_counts.most_common():
        print(f"   {v:3d}  {k}")
    print()
    print("top sources:")
    for k, v in platform_counts.most_common(10):
        print(f"   {v:4d}  {k}")
    print()
    print("what nearly every email contains:")
    for k, v in sorted(common.items(), key=lambda kv: -kv[1]["count"]):
        print(f"   {v['pct']:5.1f}%  ({v['count']:4d})  {k}")
    print()
    print(f"wrote {OUT_CSV.name}, {OUT_REJ.name}, {OUT_JSON.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
