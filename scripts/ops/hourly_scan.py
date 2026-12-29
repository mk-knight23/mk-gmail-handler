#!/usr/bin/env python3
"""Hourly recruitment cycle: scan -> classify -> match -> reply.

Designed to run unattended from launchd every hour. Idempotent: a message that
has already produced a decision never produces a second one, so overlapping
runs and restarts cannot double-reply.

    ./.venv/bin/python scripts/hourly_scan.py [--mode draft|send] [--dry] [--limit N]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from gmail_handler.classify import classify                      # noqa: E402
from gmail_handler.config import load_config                     # noqa: E402
from gmail_handler.extract import extract_facts, remote_note     # noqa: E402
from gmail_handler.db import audit, init_db, kv_get, kv_set, transaction      # noqa: E402
from gmail_handler.knowledge import KnowledgeBase                # noqa: E402
from gmail_handler.matching import match_message                 # noqa: E402
from gmail_handler.notify import Notifier                        # noqa: E402
from gmail_handler.outreach import build_outreach                # noqa: E402
from gmail_handler.policy import PolicyContext, decide as policy_decide  # noqa: E402
from gmail_handler.reply_targeting import (evaluate, is_bounce, is_free_mail_bait)  # noqa: E402

SNAPSHOT = ROOT / "data" / "hourly_snapshot.json"
STATE = ROOT / "data" / "hourly_state.json"
LOOKBACK_HOURS_DEFAULT = 48
MAX_REPLIES_PER_RUN = 12          # deliverability guard, per research
MAX_FAILED_ATTEMPTS = 3           # failed sends before we stop retrying
FAILED_RETRY_WINDOW_HOURS = 24    # attempts older than this don't count
FAILED_RETRY_BACKOFF_HOURS = 6    # minimum gap between retries of one decision


def _resume_attachment(cfg) -> str:
    """Resolve the candidate's AI resume PDF for a request_resume reply."""
    try:
        prof = json.loads(cfg.profile_json_path.read_text(encoding="utf-8"))
        rel = (prof.get("resumeVariants") or {}).get("ai")
        if rel:
            cand = (cfg.profile_json_path.parent / rel).resolve()
            if cand.exists():
                return str(cand)
        rp = (cfg.profile_json_path.parent / prof.get("resumePath", "resume.pdf")).resolve()
        if rp.exists():
            return str(rp)
    except Exception:
        pass
    for pat in ("knowledge/resumes/ai/*Classic*.pdf", "knowledge/resumes/ai/*.pdf"):
        hits = sorted(ROOT.glob(pat))
        if hits:
            return str(hits[0])
    return ""


def msg_key(email: str, subject: str, date: str) -> str:
    raw = f"{(email or '').lower()}|{(subject or '').lower().strip()}|{date or ''}"
    return "bw:" + hashlib.sha256(raw.encode()).hexdigest()[:24]


def scrape(lookback_hours: int, full: bool = False) -> dict:
    if full:
        url = "https://mail.google.com/mail/u/0/#inbox"
        maxn, pages = "1000", "40"
    else:
        # -in:sent / -in:drafts are essential: without them our OWN outgoing
        # replies reappear as "new mail" and get answered again.
        url = ("https://mail.google.com/mail/u/0/#search/"
               f"newer_than%3A{max(1, lookback_hours // 24)}d"
               "%20-in%3Asent%20-in%3Adrafts%20-in%3Achats")
        maxn, pages = "150", "4"
    cmd = [
        str(ROOT / ".venv" / "bin" / "python"), str(ROOT / "scripts" / "ops" / "browser_inbox.py"),
        "--url", url, "--max", maxn, "--pages", pages, "--fresh",
        "--out", str(SNAPSHOT),
    ]
    try:
        proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=500)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "browser_inbox timeout"}
    if proc.returncode != 0:
        return {"ok": False, "error": f"browser_inbox exit {proc.returncode}: "
                                      f"{(proc.stderr or proc.stdout or '')[-300:]}"}
    if not SNAPSHOT.exists():
        return {"ok": False, "error": (proc.stderr or proc.stdout or "")[-400:]}
    return json.loads(SNAPSHOT.read_text())


def _norm_subj(s: str) -> str:
    s = (s or "").lower().strip()
    # Strip stacked prefixes: "RE: Fwd: Hello" -> "hello"
    s = re.sub(r"^((re|fwd|fw|aw)\s*:\s*)+", "", s)
    return re.sub(r"\s+", " ", s)


def already_replied(conn, email: str, subject: str, cooldown_hours: int = 24) -> str:
    """Hard guard against ever emailing the same person twice.

    Two independent checks:
      1. identical recipient + normalised subject already in send_ledger
      2. ANY reply to this recipient inside the cooldown window
    Returns a reason string, or '' when it is safe to reply.
    """
    email = (email or "").lower().strip()
    ns = _norm_subj(subject)
    rows = conn.execute(
        "SELECT to_addr, subject, sent_at FROM send_ledger").fetchall()
    now = time.time()
    for r in rows:
        if (r["to_addr"] or "").lower().strip() != email:
            continue
        if _norm_subj(r["subject"]) == ns:
            return f"already replied to this exact thread ({email})"
        if now - (r["sent_at"] or 0) < cooldown_hours * 3600:
            return f"replied to {email} within the last {cooldown_hours}h"
    return ""


def begin_send_attempt(conn, item: dict, action: str, account: str,
                       *, now: float | None = None) -> int | None:
    """Persist the decision as status='sending' and a durable send intent.

    Written BEFORE the provider call so a crash mid-send leaves a 'sending'
    decision row that the planning loop will never treat as retryable.
    """
    now = time.time() if now is None else now
    from gmail_handler.reconcile import begin_intent, body_hash, operation_id, prior_attempt
    with transaction(conn):
        if prior_attempt(conn, account, item["key"], item.get("email", "")):
            return None
        claimed = conn.execute(
            """INSERT INTO decisions
               (idempotency_key, message_id, thread_id, category, action,
                confidence, reasons, subject, body, status, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(idempotency_key) DO UPDATE SET
                   action=excluded.action, subject=excluded.subject, body=excluded.body,
                   status='sending', updated_at=excluded.updated_at
               WHERE decisions.status IN ('failed','sending')
                     AND NOT EXISTS(SELECT 1 FROM send_ledger WHERE decision_id=decisions.id)
                     AND NOT EXISTS(SELECT 1 FROM send_intents WHERE decision_id=decisions.id
                                    AND state NOT IN ('FAILED','CANCELLED'))""",
            (item["idem"], item["key"], item["key"], item["category"], action,
             float(item.get("confidence") or 0),
             json.dumps([item.get("reason", "")]),
             item.get("reply_subject", ""), item.get("body", ""),
             "sending", now, now),
        )
        if not claimed.rowcount:
            return None
        row = conn.execute(
            "SELECT id FROM decisions WHERE idempotency_key=?", (item["idem"],)
        ).fetchone()
        decision_id = row["id"] if row else None
        if decision_id is None:
            raise RuntimeError("missing outbound decision")
        begin_intent(
            conn, operation_id=operation_id(account, decision_id, item["key"]),
            decision_id=decision_id, account=account, thread_id=item["key"],
            to_addr=item.get("email", ""), subject=item.get("reply_subject", ""),
            body_hash=body_hash(item.get("body", "")), now=now,
        )
    return decision_id


def resolve_send_outcome(action: str, res) -> str:
    """Map a transport result to ``sent`` / ``draft`` / ``send_unknown`` / ``failed``.

    Only a send whose Send control was actually clicked, without a provider id,
    is ambiguous (``send_unknown``). A refusal before the click is a
    deterministic, retryable failure.
    """
    if action == "draft":
        return "draft" if (res.ok and res.mode == "draft") else "failed"
    if res.ok and res.mode == "sent":
        return "sent" if getattr(res, "gmail_message_id", None) else "send_unknown"
    if res.mode == "send_unknown" and bool(getattr(res, "dispatched", False)):
        return "send_unknown"
    return "failed"


def finish_send_attempt(conn, item: dict, outcome: str, detail: str,
                        account: str, decision_id: int,
                        *, now: float | None = None, gmail_id: str = "") -> None:
    """A browser signal without a provider ID still requires reconciliation."""
    from gmail_handler.reconcile import (
        complete_intent, mark_intent_failed, mark_intent_unknown, operation_id,
    )
    now = time.time() if now is None else now
    op_id = operation_id(account, decision_id, item["key"])
    if outcome == "sent" and gmail_id.strip():
        complete_intent(conn, op_id, gmail_id, now=now)
    elif outcome == "draft":
        conn.execute(
            "UPDATE send_intents SET state='CANCELLED', error=?, updated_at=?"
            " WHERE operation_id=?",
            ("draft saved (not sent)", now, op_id))
    elif outcome == "send_unknown":
        mark_intent_unknown(conn, op_id, detail or "provider outcome unresolved", now=now)
    else:
        # Nothing was clicked (refused/unavailable): deterministic failure, retryable.
        mark_intent_failed(conn, op_id, detail or "not dispatched", now=now)


def failed_retry_skip_reason(conn, idem: str, *, now: float | None = None,
                             max_attempts: int = MAX_FAILED_ATTEMPTS,
                             window_hours: float = FAILED_RETRY_WINDOW_HOURS,
                             backoff_hours: float = FAILED_RETRY_BACKOFF_HOURS
                             ) -> str:
    """Return a reason if a previously failed decision must not be retried now.

    Returns '' when the decision is missing, not failed, or eligible for a
    retry. Guards:
      * already failed >= max_attempts within window_hours -> give up
      * previous attempt within backoff_hours -> wait
    """
    try:
        row = conn.execute(
            "SELECT status, attempts, last_attempt_at, updated_at FROM decisions"
            " WHERE idempotency_key=?", (idem,)).fetchone()
    except Exception:                                      # noqa: BLE001
        return ""
    if not row or row["status"] != "failed":
        return ""
    now = time.time() if now is None else now
    attempts = int(row["attempts"] or 0)
    last = row["last_attempt_at"]
    if last is None:
        last = row["updated_at"]
    last = float(last or 0)

    if attempts >= max_attempts and last and (now - last) < window_hours * 3600:
        return (f"failed {attempts} times within {int(window_hours)}h — "
                "retry budget exhausted")
    if last and (now - last) < backoff_hours * 3600:
        return (f"retry backoff: last attempt "
                f"{int(max(0, now - last) // 60)}m ago")
    return ""


def apply_mode_cap(mode: str, mode_override: str | None) -> str:
    """Operator `mode_override == 'draft'` is a hard cap: never escalate to send."""
    if mode_override not in (None, "draft", "send"):
        return "dry_run"
    if mode_override == "draft" and mode == "send":
        return "draft"
    return mode


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["draft", "send"], default=None)
    ap.add_argument("--dry", action="store_true", help="classify and plan only")
    ap.add_argument("--limit", type=int, default=MAX_REPLIES_PER_RUN)
    ap.add_argument("--lookback", type=int, default=LOOKBACK_HOURS_DEFAULT)
    ap.add_argument("--snapshot", help="process this snapshot JSON instead of scraping")
    ap.add_argument("--full", action="store_true",
                    help="scan the whole inbox (paginated) instead of recent mail")
    args = ap.parse_args()

    cfg = load_config(reload=True)
    conn = init_db(cfg.db_path)
    kb = KnowledgeBase(cfg.profile_json_path, cfg.answers_json_path,
                       cfg.resume_verified_path)
    notifier = Notifier(cfg.log_dir / "notifications.log",
                        macos_banner=bool(cfg.get("notifications.macos_banner", True)))

    if cfg.stop_file.exists():
        print(json.dumps({"ok": False, "halted": "STOP file present"}))
        return 0
    if kv_get(conn, "paused", "0") == "1":
        print(json.dumps({"ok": False, "halted": "paused by operator"}))
        return 0

    # Keep applications in sync with MK AutoApply (read-only, idempotent, ~0.3 s).
    try:
        from gmail_handler.matching import import_ledger
        ledger_sync = import_ledger(conn, cfg.ledger_path)
        if not ledger_sync.get("ok"):
            audit(conn, "hourly", "ledger_sync_skipped", str(cfg.ledger_path), ledger_sync)
    except Exception as exc:                              # noqa: BLE001
        audit(conn, "hourly", "ledger_sync_error", str(cfg.ledger_path),
              {"error": str(exc)[:150]})

    # Mode precedence: explicit CLI flag > operator override (set from the
    # dashboard or `mkgh mode`) > config default. The legacy `reply_mode` key
    # is ignored and removed — a stale value must never force sends.
    if kv_get(conn, "reply_mode") is not None:
        conn.execute("DELETE FROM kv WHERE key='reply_mode'")
        conn.commit()
        audit(conn, "hourly", "cleanup", "kv.reply_mode", {"reason": "removed stale override"})

    mode_override = kv_get(conn, "mode_override")
    requested_mode = args.mode or mode_override or str(cfg.get("mode.default", "draft"))
    if requested_mode not in ("dry_run", "draft", "send"):
        requested_mode = "draft"
    mode = apply_mode_cap(requested_mode, mode_override)
    mode_capped = mode != requested_mode

    if args.snapshot:
        snap = json.loads(Path(args.snapshot).read_text(encoding="utf-8"))
    else:
        snap = scrape(args.lookback, full=args.full)
    if not snap.get("ok"):
        kv_set(conn, "last_run_at", str(time.time()))
        kv_set(conn, "last_run_error", str(snap.get("error", ""))[:500])
        print(json.dumps({"ok": False, "error": "scrape failed",
                          "detail": str(snap.get("error", ""))[:300]}))
        return 1

    rows = snap.get("rows", [])

    # Persist thread + message state so "what do we owe a reply to" is answerable.
    try:
        from gmail_handler.ingest import link_threads, mark_outbound, record_sweep
        ingested = record_sweep(conn, rows)
        ingested["linked"] = link_threads(conn)
        ingested["outbound"] = mark_outbound(conn)
    except Exception as exc:                              # noqa: BLE001
        ingested = {"messages_new": 0, "threads": 0, "error": str(exc)[:150]}

    stats = {"scanned": len(rows), "new": 0, "eligible": 0, "skipped_robot": 0,
             "skipped_other": 0, "sent": 0, "drafted": 0, "failed": 0,
             "interviews": 0, "rejections": 0, "replies": [],
             "threads": ingested.get("threads", 0),
             "messages_new": ingested.get("messages_new", 0)}
    if mode_capped:
        stats["mode_capped"] = {"requested": requested_mode, "effective": mode,
                                "mode_override": mode_override}

    plan = []
    seen_people: set[str] = set()
    for r in rows:
        email = (r.get("email") or "").strip()
        subject = (r.get("subject") or "").strip()
        date = (r.get("date") or "").strip()
        key = msg_key(email, subject, date)

        idem = f"hourly:v1:{key}"
        existing = conn.execute(
            "SELECT status FROM decisions WHERE idempotency_key=?", (idem,)
        ).fetchone()
        if existing:
            if existing["status"] != "failed":
                continue
            # A failed attempt may be retried; anything else is final.
            # Backoff: keep counting attempts on the existing row and skip
            # retries while it is cooling down or out of budget.
            skip_reason = failed_retry_skip_reason(conn, idem)
            if skip_reason:
                stats["skipped_backoff"] = stats.get("skipped_backoff", 0) + 1
                continue
        stats["new"] += 1

        c = classify(subject=subject, body=r.get("snippet", "") or "",
                     from_addr=email)
        # A bounce means we emailed a dead address. Block it immediately so we
        # never repeat it — repeated bounces damage sender reputation.
        if is_bounce(subject, r.get("snippet", "") or ""):
            conn.execute(
                "INSERT OR IGNORE INTO blocks(kind,value,reason,created_at) VALUES(?,?,?,?)",
                ("sender", email.lower(), "bounced — address does not exist", time.time()))
            conn.execute(
                """UPDATE decisions SET status='bounced'
                   WHERE id IN (SELECT decision_id FROM send_ledger WHERE to_addr=?)""",
                (email.lower(),))
            conn.execute(
                """INSERT OR IGNORE INTO decisions
                   (idempotency_key, message_id, thread_id, category, action,
                    confidence, reasons, status, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (idem, key, key, "bounce", "skip", 1.0,
                 json.dumps(["delivery failure — recipient blocked"]),
                 "skipped", time.time(), time.time()))
            stats["skipped_other"] += 1
            continue
        m = match_message(conn, subject, r.get("snippet", "") or "", email,
                          r.get("name", "") or "")
        if c.category in ("interview_invitation", "interview_scheduling"):
            stats["interviews"] += 1
        if c.category == "rejection":
            stats["rejections"] += 1

        elig = evaluate(
            email=email,
            from_name=r.get("name", "") or "",
            category=c.category,
            confidence=c.confidence,
            thread_already_replied=False,
            matched_application=m.matched,
            suspicious_signals=c.suspicious_signals,
            free_mail_bait=is_free_mail_bait(email, r.get("snippet", "") or ""),
        )
        if not elig.eligible:
            if "no human inbox" in elig.reason:
                stats["skipped_robot"] += 1
            else:
                stats["skipped_other"] += 1
            conn.execute(
                """INSERT OR IGNORE INTO decisions
                   (idempotency_key, message_id, thread_id, category, action,
                    confidence, reasons, status, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (idem, key, key, c.category, "skip", c.confidence,
                 json.dumps([elig.reason]), "skipped", time.time(), time.time()))
            continue

        stats["eligible"] += 1

        # One reply per human per run — never two emails to the same person.
        if email.lower() in seen_people:
            continue

        # Hard guard: never email the same person twice for the same thing.
        dupe = already_replied(conn, email, subject)
        if dupe:
            stats["skipped_other"] += 1
            conn.execute(
                """INSERT OR IGNORE INTO decisions
                   (idempotency_key, message_id, thread_id, category, action,
                    confidence, reasons, status, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (idem, key, key, c.category, "skip", c.confidence,
                 json.dumps([dupe]), "skipped", time.time(), time.time()))
            continue

        # Only name the role when the ledger match is actually confident.
        # Naming the wrong role to a recruiter is worse than naming none.
        role = (m.title if (m.matched and m.confidence >= 0.85
                            and not getattr(m, "ambiguous", False)) else None)

        snip = (r.get("snippet") or "").lower()
        ctx = ""
        if re.search(r"non[- ]disclosure|\bnda\b", snip):
            ctx = ("I'll review and sign the NDA today, and I'm ready to give availability "
                   "for the next round as soon as it's sent.")
        elif re.search(r"questionnaire|complete a brief|export control", snip):
            ctx = "I'll complete the questionnaire and send it back today."

        facts = extract_facts(f"{subject} {r.get('snippet') or ''}")
        if not ctx and facts.get("work_mode") in ("onsite", "hybrid"):
            ctx = remote_note(facts)

        reply = build_outreach(
            kb, seed=key, recruiter=r.get("name", "") or "",
            recruiter_email=email,
            company=m.company, role=role,
            subject_in=subject, kind=elig.kind,
            category=c.category,
            context_line=ctx,
        )
        seen_people.add(email.lower())
        plan.append({"key": key, "idem": idem, "email": email, "subject": subject,
                     "date": date, "category": c.category,
                     "confidence": round(c.confidence, 2), "kind": elig.kind,
                     "company": m.company, "role": m.title,
                     "matched": bool(m.matched),
                     "match_confidence": round(float(m.confidence or 0), 2),
                     "ambiguous": bool(getattr(m, "ambiguous", False)),
                     "facts": facts if facts.get("rate") or facts.get("location") else None,
                     "injection": bool(c.injection),
                     "suspicious": list(c.suspicious_signals or []),
                     "reply_subject": reply.subject, "body": reply.body,
                     "lines": reply.lines, "reason": elig.reason})

    plan = plan[: args.limit]

    if args.dry or mode == "dry_run":
        print(json.dumps({"ok": True, "dry_run": True, "mode": mode,
                          "stats": stats, "plan": plan}, indent=2, default=str))
        return 0

    # ------------------------------------------------------------ execute
    results = []
    if plan:
        from gmail_handler.google.browser_mail import BrowserMailer
        with BrowserMailer(verbose=False) as mailer:
            hour_cap = int(cfg.get("safety.max_sends_per_hour", 12))
            day_cap = int(cfg.get("safety.max_sends_per_day", 40))
            for item in plan:
                if cfg.stop_file.exists() or kv_get(conn, "paused", "0") == "1":
                    stats["halted"] = "STOP or paused mid-run"
                    break
                _now = time.time()
                _h = conn.execute("SELECT count(*) FROM send_ledger WHERE sent_at > ?", (_now - 3600,)).fetchone()[0]
                _d = conn.execute("SELECT count(*) FROM send_ledger WHERE sent_at > ?", (_now - 86400,)).fetchone()[0]
                if _h >= hour_cap or _d >= day_cap:
                    stats["skipped_cap"] = stats.get("skipped_cap", 0) + 1
                    break
                blocked_row = conn.execute(
                    "SELECT reason FROM blocks WHERE kind='sender' AND value=?",
                    (item["email"].lower(),),
                ).fetchone()
                # Every outbound message passes the single permission engine.
                pdec = policy_decide(PolicyContext(
                    category=item["category"],
                    confidence=float(item["confidence"]),
                    mode=mode,
                    paused=(kv_get(conn, "paused", "0") == "1"),
                    stop_file=cfg.stop_file.exists(),
                    matched=bool(item.get("matched")),
                    match_confidence=float(item.get("match_confidence") or 0.0),
                    match_ambiguous=bool(item.get("ambiguous")),
                    injection=bool(item.get("injection")),
                    suspicious_signals=list(item.get("suspicious") or []),
                    calendar_known=False,
                    sender_blocked=bool(blocked_row),
                    sender_block_reason=blocked_row["reason"] if blocked_row else "",
                    thread_closed=bool(conn.execute(
                        "SELECT 1 FROM threads WHERE lower(subject)=lower(?) AND status='closed'",
                        (item["subject"],)).fetchone()),
                    is_auto_reply=bool(
                        re.search(r"auto(matic)?[- ]?(reply|response)|out of office", item["subject"], re.I)
                        or re.search(r"no-?reply|do-?not-?reply", item["email"], re.I)),
                    is_self=item["email"].lower() == str(cfg.get("account.email", "")).lower(),
                    unknown_info=False,
                ), cfg)
                item["policy"] = pdec.action
                if pdec.action not in ("send", "draft"):
                    stats["skipped_policy"] = stats.get("skipped_policy", 0) + 1
                    conn.execute(
                        """INSERT OR IGNORE INTO decisions
                           (idempotency_key, message_id, thread_id, category, action,
                            confidence, reasons, subject, body, status, created_at, updated_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (item["idem"], item["key"], item["key"], item["category"],
                         pdec.action, item["confidence"],
                         json.dumps([item["reason"], *pdec.reasons]),
                         item["reply_subject"], item["body"], "escalated",
                         time.time(), time.time()))
                    conn.commit()
                    continue
                action = pdec.action
                att = _resume_attachment(cfg) if item["category"] == "request_resume" else ""
                if item["category"] == "request_resume" and not att:
                    stats["skipped_other"] = stats.get("skipped_other", 0) + 1
                    continue
                account = str(cfg.get("account.email", ""))
                from gmail_handler.reconcile import send_enabled
                if action == "send" and not send_enabled(conn, cfg):
                    stats["halted"] = "send disabled"
                    break
                decision_id = begin_send_attempt(conn, item, action, account)
                if decision_id is None:
                    stats["skipped_other"] = stats.get("skipped_other", 0) + 1
                    continue
                res = mailer.reply(
                    from_email=item["email"],
                    subject_hint=item["subject"],
                    body=item["body"],
                    mode=action,
                    attachment=att or None,
                    can_send=lambda: send_enabled(conn, cfg),
                )
                if res.ok and res.mode in ("sent", "draft"):
                    time.sleep(random.uniform(4.0, 10.0))
                outcome = resolve_send_outcome(action, res)
                item["result"] = outcome
                item["detail"] = res.detail
                results.append(item)
                if outcome == "sent":
                    stats["sent"] += 1
                elif outcome == "draft":
                    stats["drafted"] += 1
                else:
                    stats["failed"] += 1

                status = "sent" if outcome == "sent" else (
                    "drafted" if outcome == "draft" else "failed")
                if outcome == "send_unknown":
                    status = "send_unknown"
                    stats[status] = stats.get(status, 0) + 1
                with transaction(conn):
                    finish_send_attempt(conn, item, outcome, str(res.detail or ""),
                                        account, decision_id, gmail_id=res.gmail_message_id or "")
                    conn.execute(
                        """INSERT INTO decisions
                           (idempotency_key, message_id, thread_id, category, action,
                            confidence, reasons, subject, body, status, created_at, updated_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                           ON CONFLICT(idempotency_key) DO UPDATE SET
                               action=excluded.action, reasons=excluded.reasons,
                               subject=excluded.subject, body=excluded.body,
                               status=excluded.status, updated_at=excluded.updated_at,
                               last_attempt_at=excluded.updated_at,
                               attempts=CASE WHEN excluded.status='failed'
                                             THEN COALESCE(attempts,0)+1
                                             ELSE attempts END""",
                        (item["idem"], item["key"], item["key"], item["category"],
                         action, item["confidence"],
                         json.dumps([item["reason"], res.detail]),
                         item["reply_subject"], item["body"], status,
                         time.time(), time.time()))
                    conn.execute(
                        "INSERT INTO audit_log(ts,actor,action,target,detail) VALUES(?,?,?,?,?)",
                        (time.time(), "hourly", status, item["email"],
                         json.dumps({"category": item["category"],
                                     "kind": item["kind"],
                                     "detail": res.detail})))
                    if outcome == "sent":
                        # Same transaction as the intent/decision so a crash cannot leave a
                        # confirmed send with no ledger row.
                        gmail_id = ""
                        try:
                            gmail_id = str(getattr(res, "gmail_message_id", None) or "")
                        except Exception:              # noqa: BLE001
                            gmail_id = ""
                        conn.execute(
                            """INSERT INTO send_ledger
                               (decision_id, sent_at, to_addr, thread_id, gmail_message_id,
                                subject, body_hash)
                               VALUES ((SELECT id FROM decisions WHERE idempotency_key=?),
                                       ?,?,?,?,?,?)""",
                            (item["idem"], time.time(), item["email"], item["key"],
                             gmail_id, item["reply_subject"],
                             hashlib.sha256(item["body"].encode()).hexdigest()))
                if outcome == "send_unknown":
                    # Independent recipients keep going; this one is recorded for review
                    # and blocked from replay by prior_attempt().
                    stats["needs_reconciliation"] = stats.get("needs_reconciliation", 0) + 1
    stats["replies"] = results

    kv_set(conn, "last_run_at", str(time.time()))
    kv_set(conn, "last_run_error", "")
    STATE.write_text(json.dumps({"at": time.time(), "mode": mode, "stats": stats},
                                indent=2, default=str))

    if stats["interviews"] or stats["rejections"] or stats["sent"]:
        notifier(
            "Recruitment agent — hourly run",
            f"{stats['interviews']} interview · {stats['rejections']} rejection · "
            f"{stats['sent']} sent · {stats['drafted']} drafted",
            {"scanned": stats["scanned"]},
        )

    print(json.dumps({"ok": True, "mode": mode, "stats": stats}, indent=2,
                     default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
