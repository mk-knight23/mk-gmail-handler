"""Application matching: tie an inbound email to a submitted application.

The AutoApply ledger is treated as strictly read-only. We import it into our
own database and match against that snapshot, so the agent can never corrupt
or lock the live application pipeline.
"""

from __future__ import annotations

import csv
import difflib
import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from .classify import ATS_DOMAINS, is_ats_domain, is_free_mail

SUBMITTED_STATUSES = {"submitted", "applied", "unknown_result_after_submit"}

_TITLE_STOPWORDS = {
    "the", "a", "an", "of", "and", "for", "to", "in", "at", "on", "with",
    "senior", "junior", "lead", "staff", "principal", "sr", "jr", "ii", "iii",
}

# Extra reply/notification domains used by ATS vendors.
EXTRA_ATS = {
    "greenhouse-mail.io", "us.greenhouse-mail.io", "eu.greenhouse-mail.io",
    "hire.lever.co", "lever.co", "ashbyhq.com", "workablemail.com",
    "hire.workable.com", "smartrecruiters.com", "myworkdayjobs.com",
    "successfactors.eu", "sapsf.com", "icims.com", "jobvite.com",
    "breezy.hr", "recruitee.com", "bamboohr.com", "workday.com",
    "ziprecruiter.com", "wellfound.com", "indeed.com", "glassdoor.com",
    "linkedin.com", "dice.com", "builtin.com", "greenhouse.io",
}


def norm_company(name: str) -> str:
    """Normalise a company name for comparison."""
    s = (name or "").lower().strip()
    s = re.sub(r"\(.*?\)", " ", s)                     # drop parentheticals
    s = re.sub(r"\b(inc|llc|ltd|limited|corp|corporation|co|gmbh|pvt|plc|sa|bv|ag)\b\.?", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return s


def _all_ats(domain: str) -> bool:
    d = (domain or "").lower()
    if is_ats_domain(d):
        return True
    return any(d == a or d.endswith("." + a) for a in EXTRA_ATS)


def domain_of(addr: str) -> str:
    m = re.search(r"@([\w.-]+)", addr or "")
    return m.group(1).lower() if m else ""


# URL patterns that embed the tenant company slug.
ATS_URL_PATTERNS = [
    r"boards\.greenhouse\.io/([a-z0-9_-]+)/",
    r"job-boards\.greenhouse\.io/([a-z0-9_-]+)/",
    r"jobs\.lever\.co/([a-z0-9_-]+)/",
    r"jobs\.ashbyhq\.com/([a-z0-9_-]+)/",
    r"apply\.workable\.com/([a-z0-9_-]+)/",
    r"([a-z0-9_-]+)\.workable\.com/",
    r"jobs\.smartrecruiters\.com/([a-z0-9_-]+)/",
    r"([a-z0-9_-]+)\.recruitee\.com/",
    r"([a-z0-9_-]+)\.breezy\.hr/",
    r"([a-z0-9_-]+)\.bamboohr\.com/",
    r"careers\.([a-z0-9_-]+)\.com/",
    r"jobs\.([a-z0-9_-]+)\.com/",
]


@dataclass
class MatchResult:
    application_id: int | None
    company: str | None
    title: str | None
    confidence: float
    signals: list[str] = field(default_factory=list)
    ambiguous: bool = False
    candidates: list[tuple[str, str, float]] = field(default_factory=list)

    @property
    def matched(self) -> bool:
        return self.application_id is not None

    def to_dict(self) -> dict:
        return {
            "matched": self.matched,
            "application_id": self.application_id,
            "company": self.company,
            "title": self.title,
            "confidence": round(self.confidence, 3),
            "ambiguous": self.ambiguous,
            "signals": self.signals,
        }


# --------------------------------------------------------------------- import
def _row_hash(row: dict) -> str:
    key = "|".join(
        str(row.get(k, "")) for k in
        ("timestamp", "platform", "job_id", "title", "company", "url", "status")
    )
    return hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()[:32]


def import_ledger(conn, csv_path: str | Path) -> dict:
    """Idempotently import the AutoApply ledger (read-only source)."""
    path = Path(csv_path)
    if not path.exists():
        return {"ok": False, "error": f"ledger not found: {path}"}

    inserted = updated = skipped = 0
    now = time.time()
    with path.open(newline="", encoding="utf-8", errors="replace") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    conn.execute("BEGIN IMMEDIATE")
    try:
        for row in rows:
            rh = _row_hash(row)
            company = (row.get("company") or "").strip()
            cn = norm_company(company)
            existing = conn.execute(
                "SELECT id, status FROM applications WHERE row_hash=?", (rh,)
            ).fetchone()
            if existing:
                if existing["status"] != (row.get("status") or ""):
                    conn.execute(
                        "UPDATE applications SET status=? WHERE id=?",
                        (row.get("status"), existing["id"]),
                    )
                    updated += 1
                else:
                    skipped += 1
                continue
            conn.execute(
                """INSERT INTO applications
                   (row_hash, applied_at, platform, job_id, title, company, company_norm,
                    url, status, reason, application_id, imported_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (rh, row.get("timestamp"), row.get("platform"), row.get("job_id"),
                 row.get("title"), company, cn, row.get("url"), row.get("status"),
                 row.get("reason"), row.get("application_id"), now),
            )
            inserted += 1
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise

    return {"ok": True, "parsed": len(rows), "inserted": inserted,
            "updated": updated, "skipped": skipped}


# -------------------------------------------------------------------- matching
def _candidate_company_strings(subject: str, body: str, from_addr: str,
                               from_name: str) -> list[tuple[str, str]]:
    """Return (candidate_string, evidence) pairs derived from the message."""
    out: list[tuple[str, str]] = []
    dom = domain_of(from_addr)

    # 1. Company slug embedded in ATS / careers URLs inside the body.
    for pat in ATS_URL_PATTERNS:
        for m in re.finditer(pat, body or "", re.I):
            slug = m.group(1)
            if slug and slug not in ("www", "jobs", "boards", "careers", "apply"):
                out.append((slug.replace("-", " "), "ats_url_slug"))

    # 2. Sender display name, when it looks like an organisation.
    if from_name:
        cleaned = re.sub(r"\b(recruiting|recruitment|talent|careers?|hr|team|no-?reply|"
                         r"notifications?|hiring|jobs?|people)\b", " ", from_name, flags=re.I)
        cleaned = re.sub(r"[^A-Za-z0-9&.\- ]+", " ", cleaned).strip(" -|,")
        if len(cleaned) >= 3 and cleaned.lower() not in ("do not reply",):
            out.append((cleaned, "sender_display_name"))

    # 3. Sender domain, unless it's a mailbox or an ATS host.
    if dom and not is_free_mail(from_addr) and not _all_ats(dom):
        base = dom.split(".")
        if len(base) >= 2:
            out.append((base[-2], "sender_domain"))

    # 4. "at <Company>" / "with <Company>" / "from <Company>" in subject+body.
    for m in re.finditer(r"\b(?:at|with|from|@)\s+([A-Z][A-Za-z0-9&.\-]{1,40}(?:\s+[A-Z][A-Za-z0-9&.\-]{1,30})?)",
                         f"{subject}\n{body}"):
        cand = m.group(1).strip(" .,-")
        if len(cand) >= 3:
            out.append((cand, "phrase_mention"))

    # Deduplicate, preserving order.
    seen, uniq = set(), []
    for cand, ev in out:
        k = norm_company(cand)
        if k and k not in seen:
            seen.add(k)
            uniq.append((cand, ev))
    return uniq


def match_message(conn, subject: str, body: str, from_addr: str = "",
                  from_name: str = "") -> MatchResult:
    """Match an inbound message to a submitted application."""
    candidates = _candidate_company_strings(subject, body, from_addr, from_name)
    if not candidates:
        return MatchResult(None, None, None, 0.0, ["no company signal in message"])

    rows = conn.execute(
        "SELECT id, company, company_norm, title, url, status, applied_at "
        "FROM applications WHERE status IN ('submitted','applied','unknown_result_after_submit')"
    ).fetchall()
    if not rows:
        return MatchResult(None, None, None, 0.0, ["ledger has no submitted applications"])

    # Group by company for quick lookup.
    by_company: dict[str, list] = {}
    for r in rows:
        by_company.setdefault(r["company_norm"], []).append(r)

    scored: list[tuple[float, object, str]] = []
    signals: list[str] = []
    for cand, evidence in candidates:
        cn = norm_company(cand)
        if not cn:
            continue
        # exact
        if cn in by_company:
            for row in by_company[cn]:
                scored.append((1.0, row, f"exact company match via {evidence}"))
            continue
        # fuzzy over the distinct company names
        best = None
        for existing_norm, group in by_company.items():
            ratio = difflib.SequenceMatcher(None, cn, existing_norm).ratio()
            # token containment catches "Amazon Web Services" vs "Amazon"
            ct, et = set(cn.split()), set(existing_norm.split())
            if ct and et and (ct <= et or et <= ct):
                ratio = max(ratio, 0.88)
            if best is None or ratio > best[0]:
                best = (ratio, existing_norm, group)
        if best and best[0] >= 0.78:
            ratio, existing_norm, group = best
            for row in group:
                scored.append((ratio, row, f"fuzzy company match ({ratio:.2f}) via {evidence}"))

    if not scored:
        return MatchResult(None, None, None, 0.0,
                           ["no ledger company matched any message signal"])

    # Prefer the highest company score, then break ties by title similarity.
    scored.sort(key=lambda t: -t[0])
    top_score = scored[0][0]
    pool = [t for t in scored if t[0] >= top_score - 0.02]

    text = f"{subject}\n{body}".lower()

    def title_score(row) -> float:
        """Fraction of the recorded role title that appears in the message.

        Token overlap beats raw sequence similarity here: a long email body
        swamps SequenceMatcher, so two roles at the same company look
        interchangeable even when one is clearly named.
        """
        title = (row["title"] or "").lower()
        tokens = {t for t in re.findall(r"[a-z0-9]+", title)
                  if t not in _TITLE_STOPWORDS and len(t) > 1}
        if not tokens:
            return 0.0
        present = sum(1 for t in tokens if t in text)
        overlap = present / len(tokens)
        ratio = difflib.SequenceMatcher(None, title, text).ratio()
        return 0.8 * overlap + 0.2 * ratio

    pool.sort(key=lambda t: -title_score(t[1]))
    best_score, best_row, evidence = pool[0]

    # Ambiguity: same company, several applications, no clear title separation.
    same_company = by_company.get(best_row["company_norm"], [])
    ambiguous = False
    if len(same_company) > 1:
        ts = sorted((title_score(r) for r in same_company), reverse=True)
        if len(ts) < 2 or ts[0] - ts[1] < 0.03:
            ambiguous = True
            signals.append(
                f"{len(same_company)} submitted applications at "
                f"{best_row['company']} and no distinguishing role signal"
            )

    signals.append(evidence)
    if best_row["title"]:
        signals.append(f"role on record: {best_row['title']}")

    confidence = min(0.97, 0.55 + 0.4 * best_score)
    if ambiguous:
        confidence = min(confidence, 0.68)

    cand_out = [
        (t[1]["company"] or "", t[1]["title"] or "", round(t[0], 2))
        for t in scored[:5]
    ]
    return MatchResult(
        application_id=best_row["id"],
        company=best_row["company"],
        title=best_row["title"],
        confidence=confidence,
        signals=signals,
        ambiguous=ambiguous,
        candidates=cand_out,
    )


def get_company_id(conn, name: str, domain: str | None = None) -> int | None:
    """Upsert a company row and return its id."""
    if not name:
        return None
    cn = norm_company(name)
    if not cn:
        return None
    row = conn.execute("SELECT id FROM companies WHERE name_norm=?", (cn,)).fetchone()
    if row:
        return row["id"]
    cur = conn.execute(
        "INSERT INTO companies(name,name_norm,domain,created_at) VALUES(?,?,?,?)",
        (name.strip(), cn, domain, time.time()),
    )
    return cur.lastrowid


def upsert_recruiter(conn, email: str, name: str = "", company_id: int | None = None) -> int:
    dom = domain_of(email)
    now = time.time()
    row = conn.execute("SELECT id FROM recruiters WHERE email=?", (email,)).fetchone()
    if row:
        conn.execute("UPDATE recruiters SET last_seen=? WHERE id=?", (now, row["id"]))
        return row["id"]
    cur = conn.execute(
        "INSERT INTO recruiters(email,name,domain,company_id,first_seen,last_seen) "
        "VALUES(?,?,?,?,?,?)",
        (email.lower(), name, dom, company_id, now, now),
    )
    return cur.lastrowid
