"""The processing pipeline.

One inbound message in, one recorded decision out. Every side effect is
idempotent: re-delivering the same Gmail message can never produce a second
draft or a second send, which is the property that matters most when a
process is restarted mid-run.

Order of operations mirrors the spec:
    detect -> retrieve thread -> extract -> classify -> match application ->
    retrieve profile -> generate reply -> policy check -> send/draft ->
    record -> prevent duplicates.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import compose, policy, reconcile
from .classify import classify
from .db import audit, kv_get, kv_set
from .google.gmail import InboundMessage
from .knowledge import KnowledgeBase
from .matching import get_company_id, match_message, upsert_recruiter
from .timeslots import parse_proposed_times

LABEL_GROUPS = {
    "interview_invitation": "Recruit/Interview",
    "interview_scheduling": "Recruit/Interview",
    "interview_confirmation": "Recruit/Interview",
    "interview_rescheduling": "Recruit/Interview",
    "offer": "Recruit/Offer",
    "rejection": "Recruit/Closed",
    "assessment_invitation": "Recruit/Assessment",
    "suspicious": "Recruit/Quarantine",
    "spam": "Recruit/Spam",
}
LABEL_NEEDS_APPROVAL = "Recruit/NeedsApproval"
LABEL_HANDLED = "Recruit/Handled"


@dataclass
class ProcessResult:
    message_id: str
    thread_id: str
    category: str
    confidence: float
    action: str            # policy intent: send | draft | escalate | quarantine | ignore | hold
    status: str = ""       # execution outcome: sent | drafted | send_unknown | reconciliation_required | ...
    company: str | None = None
    matched: bool = False
    sent: bool = False
    draft_id: str | None = None
    reasons: list[str] = field(default_factory=list)
    skipped_reason: str | None = None

    def to_dict(self) -> dict:
        return {
            "message_id": self.message_id,
            "thread_id": self.thread_id,
            "category": self.category,
            "confidence": round(self.confidence, 3),
            "action": self.action,
            "status": self.status,
            "company": self.company,
            "matched": self.matched,
            "sent": self.sent,
            "draft_id": self.draft_id,
            "reasons": self.reasons,
            "skipped_reason": self.skipped_reason,
        }


class Processor:
    def __init__(self, conn, cfg, kb: KnowledgeBase, gmail=None, calendar=None,
                 notifier=None, clock=None):
        self.conn = conn
        self.cfg = cfg
        self.kb = kb
        self.gmail = gmail
        self.calendar = calendar
        self.notifier = notifier
        self.clock = clock or time.time
        self._labels_ready = False

    # ------------------------------------------------------------------ state
    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.cfg.timezone)

    def mode(self) -> str:
        override = kv_get(self.conn, "mode_override")
        if override in ("dry_run", "draft", "send"):
            return override
        default = self.cfg.get("mode.default", "draft")
        # An unrecognised override or default must never widen the effective mode.
        return default if default in ("dry_run", "draft", "send") else "dry_run"

    def paused(self) -> bool:
        return kv_get(self.conn, "paused", "0") == "1"

    def stop_file_present(self) -> bool:
        return self.cfg.stop_file.exists()

    # ----------------------------------------------------------------- labels
    def ensure_labels(self) -> None:
        if self._labels_ready or self.gmail is None:
            return
        try:
            for name in set(LABEL_GROUPS.values()) | {LABEL_NEEDS_APPROVAL, LABEL_HANDLED}:
                self.gmail.ensure_label(name)
            self._labels_ready = True
        except Exception:
            self._labels_ready = False

    # -------------------------------------------------------------- rate caps
    def _send_counts(self) -> tuple[int, int]:
        now = self.clock()
        hour = self.conn.execute(
            "SELECT COUNT(*) c FROM send_ledger WHERE sent_at > ?", (now - 3600,)
        ).fetchone()["c"]
        day = self.conn.execute(
            "SELECT COUNT(*) c FROM send_ledger WHERE sent_at > ?", (now - 86400,)
        ).fetchone()["c"]
        return hour, day

    def _thread_send_count(self, thread_id: str) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) c FROM send_ledger WHERE thread_id=?", (thread_id,)
        ).fetchone()
        return row["c"] if row else 0

    def rate_limit_block(self, thread_id: str) -> str | None:
        hour, day = self._send_counts()
        if hour >= int(self.cfg.get("safety.max_sends_per_hour", 12)):
            return f"hourly send cap reached ({hour})"
        if day >= int(self.cfg.get("safety.max_sends_per_day", 40)):
            return f"daily send cap reached ({day})"
        if self._thread_send_count(thread_id) >= int(
            self.cfg.get("safety.max_sends_per_thread", 3)
        ):
            return "per-thread send cap reached"
        return None

    # ----------------------------------------------------------------- blocks
    def sender_blocked(self, email: str) -> tuple[bool, str]:
        email = (email or "").lower()
        row = self.conn.execute(
            "SELECT reason FROM blocks WHERE kind='sender' AND value=?", (email,)
        ).fetchone()
        if row:
            return True, row["reason"] or "blocked"
        for dom in self.cfg.get("safety.blocked_domains") or []:
            if email.endswith("@" + dom.lower()):
                return True, f"domain {dom} blocked"
        return False, ""

    # --------------------------------------------------------------- threading
    def _thread_context(self, thread_id: str, before_ts: float) -> list[str]:
        rows = self.conn.execute(
            "SELECT category FROM messages WHERE thread_id=? AND direction='in' "
            "AND category IS NOT NULL AND received_at < ? ORDER BY received_at",
            (thread_id, before_ts),
        ).fetchall()
        return [r["category"] for r in rows]

    def _thread_row(self, thread_id: str):
        return self.conn.execute(
            "SELECT * FROM threads WHERE id=?", (thread_id,)
        ).fetchone()

    # ------------------------------------------------------------------ main
    def process_message(self, msg: InboundMessage) -> ProcessResult:
        conn = self.conn

        # --- 1. duplicate processing guard ------------------------------
        existing = conn.execute(
            "SELECT category, confidence FROM messages WHERE id=? AND processed_at IS NOT NULL",
            (msg.id,),
        ).fetchone()
        if existing:
            return ProcessResult(
                msg.id, msg.thread_id, existing["category"] or "unknown",
                existing["confidence"] or 0.0, "already_processed", "skipped",
                skipped_reason="message already processed",
            )

        self_email = (self.cfg.account_email or "").lower()
        is_self = (msg.from_addr or "").lower() == self_email

        # --- 2. persist the raw message --------------------------------
        conn.execute(
            """INSERT INTO messages
               (id, thread_id, rfc_message_id, direction, from_addr, from_name, to_addr,
                subject, received_at, snippet, body_text, has_attachment, label_ids,
                injection_flag)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET
                 thread_id=excluded.thread_id, body_text=excluded.body_text""",
            (msg.id, msg.thread_id, msg.rfc_message_id, "in", msg.from_addr,
             msg.from_name, msg.to_addr, msg.subject, msg.received_at, msg.snippet,
             msg.body_text, int(msg.has_attachment), json.dumps(msg.label_ids), 0),
        )

        # --- 3. classify (with thread context) ------------------------
        prior = self._thread_context(msg.thread_id, msg.received_at)
        cls = classify(
            subject=msg.subject, body=msg.body_text, from_addr=msg.from_addr,
            reply_to=msg.reply_to, thread_context=prior,
            has_attachment=msg.has_attachment,
        )
        conn.execute(
            "UPDATE messages SET category=?, confidence=?, rationale=?, injection_flag=? "
            "WHERE id=?",
            (cls.category, cls.confidence, json.dumps(cls.to_dict()),
             int(cls.injection), msg.id),
        )

        # --- 4. match to a submitted application ----------------------
        thread = self._thread_row(msg.thread_id)
        match = None
        if thread and thread["application_id"]:
            app = conn.execute(
                "SELECT id, company, title FROM applications WHERE id=?",
                (thread["application_id"],),
            ).fetchone()
            class _M:
                def __init__(self, row):
                    self.application_id = row["id"]
                    self.company = row["company"]
                    self.title = row["title"]
                    self.confidence = thread["match_confidence"] or 0.8
                    self.ambiguous = False
                    self.signals = ["thread already linked to an application"]
            match = _M(app) if app else None
        if match is None:
            match = match_message(conn, msg.subject, msg.body_text,
                                  msg.from_addr, msg.from_name)

        company_id = None
        if match and match.matched:
            company_id = get_company_id(conn, match.company or "")
        elif msg.from_name:
            company_id = get_company_id(conn, msg.from_name)

        if msg.from_addr:
            upsert_recruiter(conn, msg.from_addr, msg.from_name, company_id)

        # --- 5. upsert the thread -------------------------------------
        now = self.clock()
        prior_status = thread["status"] if thread else "open"
        if thread is None:
            conn.execute(
                """INSERT INTO threads
                   (id, subject, company_id, application_id, first_seen, last_inbound,
                    status, match_confidence, match_signals)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (msg.thread_id, msg.subject, company_id,
                 match.application_id if match and match.matched else None,
                 now, now, "open",
                 match.confidence if match else None,
                 json.dumps(match.signals if match else [])),
            )
        else:
            reopen = (
                prior_status == "closed"
                and not is_self
                and cls.category not in ("rejection", "offer", "spam", "suspicious")
                and thread["closed_reason"] not in ("rejection", "offer")
            )
            conn.execute(
                "UPDATE threads SET last_inbound=?, "
                "company_id=COALESCE(company_id,?), "
                "application_id=COALESCE(application_id,?), "
                "status=CASE WHEN ? THEN 'open' ELSE status END, "
                "closed_reason=CASE WHEN ? THEN NULL ELSE closed_reason END "
                "WHERE id=?",
                (now, company_id,
                 match.application_id if match and match.matched else None,
                 int(reopen), int(reopen), msg.thread_id),
            )
            if reopen:
                prior_status = "open"
        thread = self._thread_row(msg.thread_id)

        # --- 6. knowledge lookup for questions -------------------------
        kb_answer = None
        unknown_info = False
        if cls.category in ("request_additional_info", "technical_screening",
                            "notice_period"):
            kb_answer = self.kb.answer_question(msg.body_text)
            unknown_info = not kb_answer.usable
        elif cls.category == "salary_expectation":
            kb_answer = self.kb.fact("salary")

        # --- 7. calendar checks ---------------------------------------
        calendar_conflict = False
        calendar_known = True
        confirmed_slot = None
        time_unparsed = False
        proposed = []
        if cls.category in ("interview_invitation", "interview_rescheduling",
                            "interview_confirmation"):
            proposed = parse_proposed_times(
                msg.body_text + "\n" + msg.subject,
                default_tz=self.cfg.timezone,
                default_duration_min=int(
                    self.cfg.get("calendar.default_duration_minutes", 45)
                ),
            )
            if not proposed:
                if cls.category == "interview_rescheduling":
                    # "Can we reschedule — send your availability?" proposes no
                    # concrete time, so there is nothing to conflict-check. We
                    # answer by offering our own real availability instead.
                    calendar_known = True
                else:
                    # A specific time was implied but we cannot read it. Never
                    # accept a slot we cannot verify.
                    time_unparsed = True
                    calendar_known = False
            elif self.calendar is not None:
                free = []
                for slot in proposed:
                    try:
                        if not self.calendar.has_conflict(slot.start, slot.end):
                            free.append(slot)
                    except Exception:
                        calendar_known = False
                        break
                if free:
                    confirmed_slot = free[0]
                    calendar_conflict = False
                elif calendar_known:
                    calendar_conflict = True
            else:
                # No calendar integration available — never assert availability.
                calendar_known = False

        # --- 8. policy ------------------------------------------------
        blocked, block_reason = self.sender_blocked(msg.from_addr)
        ctx = policy.PolicyContext(
            category=cls.category,
            confidence=cls.confidence,
            mode=self.mode(),
            paused=self.paused(),
            stop_file=self.stop_file_present(),
            matched=bool(match and match.matched),
            match_confidence=match.confidence if match else 0.0,
            match_ambiguous=bool(match and getattr(match, "ambiguous", False)),
            injection=cls.injection,
            suspicious_signals=cls.suspicious_signals,
            calendar_conflict=calendar_conflict,
            calendar_known=calendar_known,
            unknown_info=unknown_info,
            sender_blocked=blocked,
            sender_block_reason=block_reason,
            thread_closed=(prior_status == "closed"),
            is_auto_reply=msg.is_auto_submitted,
            is_self=is_self,
        )
        decision = policy.decide(ctx, self.cfg)

        # --- 9. composition ------------------------------------------
        draft = None
        if decision.action in (policy.SEND, policy.DRAFT, policy.ESCALATE):
            slots_text = []
            if cls.category in ("availability_inquiry", "interview_scheduling",
                                "interview_rescheduling"):
                slots_text = self._propose_slots()
            extra = {
                "confirmed_slot": confirmed_slot.label() if confirmed_slot else None,
                "time_unparsed": time_unparsed,
                "attachments": self._resume_attachments()
                if cls.category == "request_resume" else [],
            }
            draft = compose.build(
                cls.category,
                kb=self.kb,
                seed=msg.thread_id,
                recruiter=msg.from_name,
                recruiter_email=msg.from_addr,
                company=match.company if match else None,
                role=match.title if match else None,
                subject_in=msg.subject,
                slots=[s.label() for s in slots_text],
                kb_answer=kb_answer,
                extra=extra,
            )

        # --- 10. idempotent decision record ---------------------------
        idem = f"v1:{msg.id}"
        row = conn.execute(
            "SELECT id FROM decisions WHERE idempotency_key=?", (idem,)
        ).fetchone()
        if row:
            conn.execute("UPDATE messages SET processed_at=? WHERE id=?", (now, msg.id))
            return ProcessResult(msg.id, msg.thread_id, cls.category, cls.confidence,
                                 "already_processed", "skipped",
                                 company=match.company if match else None,
                                 matched=bool(match and match.matched),
                                 skipped_reason="decision already exists")

        cur = conn.execute(
            """INSERT INTO decisions
               (idempotency_key, message_id, thread_id, category, action, confidence,
                reasons, template, subject, body, status, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (idem, msg.id, msg.thread_id, cls.category, decision.action,
             cls.confidence, json.dumps(decision.reasons),
             draft.template if draft else None,
             draft.subject if draft else None,
             draft.body if draft else None,
             "pending", now, now),
        )
        decision_id = cur.lastrowid

        # --- 11. execute ---------------------------------------------
        sent = False
        draft_id = None
        status = decision.action

        if decision.action == policy.SEND and draft is not None:
            if self.stop_file_present() or self.paused():
                decision.action = policy.HOLD
                decision.reasons.append("halted immediately before send (STOP or paused)")
                status = policy.HOLD
            else:
                block = self.rate_limit_block(msg.thread_id)
                dup = self._duplicate_send(msg.thread_id, draft.body)
                if block:
                    decision.reasons.append(f"send blocked: {block}")
                    status = "rate_limited"
                elif dup:
                    decision.reasons.append("identical reply already sent to this thread")
                    status = "duplicate_blocked"
                elif self.gmail is None:
                    decision.reasons.append("no Gmail channel available")
                    status = "no_channel"
                else:
                    body_hash = hashlib.sha256(draft.body.encode()).hexdigest()
                    outcome = reconcile.guarded_send(
                        conn,
                        self.gmail,
                        cfg=self.cfg, account=self.cfg.account_email,
                        decision_id=decision_id,
                        thread_id=msg.thread_id,
                        to_addr=msg.from_addr,
                        subject=draft.subject,
                        body=draft.body,
                        in_reply_to=msg.rfc_message_id or None,
                        references=msg.rfc_message_id or None,
                        attachments=draft.attachments or None,
                        now=self.clock(),
                    )
                    if outcome["status"] == "sent":
                        sent = True
                        status = "sent"
                        try:
                            conn.execute(
                                "INSERT INTO send_ledger(decision_id, sent_at, to_addr, thread_id,"
                                " gmail_message_id, subject, body_hash) VALUES (?,?,?,?,?,?,?)",
                                (decision_id, self.clock(), msg.from_addr, msg.thread_id,
                                 outcome.get("gmail_id", ""), draft.subject, body_hash),
                            )
                        except Exception as exc:            # noqa: BLE001
                            decision.reasons.append(
                                f"send confirmed (intent {outcome['operation_id']}) "
                                f"but ledger write failed: {exc}")
                        conn.execute(
                            "UPDATE threads SET last_outbound=?, followups_sent=0 WHERE id=?",
                            (self.clock(), msg.thread_id),
                        )
                        self._record_outbound(msg, draft)
                    elif outcome["status"] == "send_unknown":
                        status = "send_unknown"
                        decision.reasons.append(
                            "send outcome unknown (needs reconciliation, will not auto-retry): "
                            f"{outcome.get('error', '')}")
                    elif outcome["status"] == "reconciliation_required":
                        status = "reconciliation_required"
                        decision.reasons.append(
                            "outbound intent already recorded "
                            f"({outcome.get('state', '')}) — routed to review, not resent")
                    else:                                   # no_channel
                        status = "no_channel"
                        decision.reasons.append(outcome.get("error", "no Gmail channel available"))

        elif decision.action in (policy.DRAFT, policy.ESCALATE) and draft is not None:
            if self.stop_file_present() or self.paused():
                decision.action = policy.HOLD
                decision.reasons.append("halted immediately before draft (STOP or paused)")
                status = policy.HOLD
            elif self.gmail is not None and self.mode() != "dry_run":
                try:
                    resp = self.gmail.create_draft(
                        to_addr=msg.from_addr,
                        subject=draft.subject,
                        body=draft.body,
                        thread_id=msg.thread_id,
                        in_reply_to=msg.rfc_message_id or None,
                        references=msg.rfc_message_id or None,
                        attachments=draft.attachments or None,
                    )
                    draft_id = resp.get("id", "")
                    status = "drafted"
                except Exception as exc:                   # noqa: BLE001
                    status = "draft_failed"
                    decision.reasons.append(f"draft error: {exc}")
            else:
                status = "draft_ready"

        conn.execute(
            "UPDATE decisions SET status=?, reasons=?, updated_at=? WHERE id=?",
            (status, json.dumps(decision.reasons), self.clock(), decision_id),
        )

        # --- 12. approvals + notifications ---------------------------
        if decision.needs_approval or decision.action == policy.QUARANTINE:
            conn.execute(
                "INSERT OR IGNORE INTO approvals(decision_id, reason, created_at) "
                "VALUES (?,?,?)",
                (decision_id, decision.approval_reason or "requires review", self.clock()),
            )
            self._notify(
                title=f"Recruitment agent: {cls.category.replace('_', ' ')}",
                message=(f"{match.company if match else msg.from_addr}: "
                         f"{decision.approval_reason or 'needs review'}"),
                detail={"message_id": msg.id, "decision_id": decision_id},
            )

        # records of assessments / offers
        if cls.category == "assessment_invitation":
            conn.execute(
                "INSERT INTO assessments(thread_id, message_id, details, created_at) "
                "VALUES (?,?,?,?)",
                (msg.thread_id, msg.id, msg.body_text[:2000], self.clock()),
            )
        if cls.category == "offer":
            conn.execute(
                "INSERT INTO offers(thread_id, message_id, company, comp_summary, created_at) "
                "VALUES (?,?,?,?,?)",
                (msg.thread_id, msg.id, match.company if match else None,
                 msg.body_text[:2000], self.clock()),
            )

        # --- 13. calendar event on accepted interview ------------------
        if confirmed_slot and cls.category == "interview_invitation" and self.calendar:
            try:
                self.calendar.create_interview_event(
                    thread_id=msg.thread_id,
                    summary=f"Interview — {match.company if match else 'Recruiter'}"
                            + (f" ({match.title})" if match and match.title else ""),
                    start=confirmed_slot.start,
                    end=confirmed_slot.end,
                    tz=confirmed_slot.tz,
                    description=(f"Recruiter: {msg.from_name} <{msg.from_addr}>\n"
                                 f"Stage: interview\nSource subject: {msg.subject}"),
                    recruiter_email=msg.from_addr,
                    reminders=[int(x) for x in
                               (self.cfg.get("calendar.reminders_minutes") or [1440, 30])],
                )
            except Exception as exc:                       # noqa: BLE001
                decision.reasons.append(f"calendar error: {exc}")

        # --- 14. labels + completion ---------------------------------
        if cls.category == "rejection":
            conn.execute(
                "UPDATE threads SET status='closed', closed_reason='rejection' WHERE id=?",
                (msg.thread_id,),
            )
        self._apply_labels(msg, cls.category, decision.needs_approval)

        conn.execute(
            "UPDATE messages SET processed_at=? WHERE id=?", (self.clock(), msg.id)
        )
        audit(conn, "processor", f"decision:{status}", msg.id, {
            "category": cls.category,
            "confidence": round(cls.confidence, 3),
            "action": decision.action,
            "sent": sent,
            "matched": bool(match and match.matched),
            "company": match.company if match else None,
        })
        kv_set(conn, "last_processed_message", msg.id)

        return ProcessResult(
            msg.id, msg.thread_id, cls.category, cls.confidence, decision.action, status,
            company=match.company if match else None,
            matched=bool(match and match.matched),
            sent=sent, draft_id=draft_id, reasons=decision.reasons,
        )

    # ------------------------------------------------------------- internals
    def _duplicate_send(self, thread_id: str, body: str) -> bool:
        h = hashlib.sha256(body.encode()).hexdigest()
        row = self.conn.execute(
            "SELECT id FROM send_ledger WHERE thread_id=? AND body_hash=?",
            (thread_id, h),
        ).fetchone()
        return row is not None

    def _record_outbound(self, msg: InboundMessage, draft) -> None:
        """Record our own outbound message so it is never re-processed."""
        synthetic_id = f"out:{hashlib.sha256((msg.thread_id + draft.body).encode()).hexdigest()[:24]}"
        self.conn.execute(
            """INSERT OR IGNORE INTO messages
               (id, thread_id, direction, from_addr, to_addr, subject, received_at,
                body_text, processed_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (synthetic_id, msg.thread_id, "out", self.cfg.account_email,
             msg.from_addr, draft.subject, self.clock(), draft.body, self.clock()),
        )

    def _propose_slots(self) -> list:
        if self.calendar is None:
            return []
        from .timeslots import free_slots
        try:
            now = datetime.now(self.tz)
            busy = self.calendar.busy_intervals(now, now + timedelta(days=14))
            busy_local = []
            for s, e in busy:
                busy_local.append((s.astimezone(self.tz), e.astimezone(self.tz)))
            return free_slots(
                busy_local, self.cfg.timezone,
                count=int(self.cfg.get("calendar.propose_slots", 3)),
                work_start=int(self.cfg.get("calendar.workday_start_hour", 10)),
                work_end=int(self.cfg.get("calendar.workday_end_hour", 19)),
                duration_min=int(self.cfg.get("calendar.default_duration_minutes", 45)),
            )
        except Exception:
            return []

    def _resume_attachments(self) -> list[str]:
        p = self.cfg.profile_json_path
        try:
            import json as _json
            prof = _json.loads(p.read_text(encoding="utf-8"))
            rel = (prof.get("resumeVariants") or {}).get("ai")
            if rel:
                candidate = (p.parent / rel).resolve()
                if candidate.exists():
                    return [str(candidate)]
            rp = (p.parent / prof.get("resumePath", "resume.pdf")).resolve()
            if rp.exists():
                return [str(rp)]
        except Exception:
            pass
        return []

    def _apply_labels(self, msg: InboundMessage, category: str, needs_approval: bool) -> None:
        if self.gmail is None:
            return
        try:
            self.ensure_labels()
            add = []
            group = LABEL_GROUPS.get(category)
            if group:
                add.append(self.gmail.ensure_label(group))
            if needs_approval:
                add.append(self.gmail.ensure_label(LABEL_NEEDS_APPROVAL))
            if add:
                self.gmail.modify_labels(msg.id, add=add)
        except Exception:
            pass

    def _notify(self, title: str, message: str, detail: dict | None = None) -> None:
        if self.notifier is None:
            return
        try:
            self.notifier(title, message, detail or {})
        except Exception:
            pass

    # ------------------------------------------------------------------- run
    def run_once(self, lookback_days: int = 3, max_messages: int = 40,
                 query: str | None = None) -> dict:
        if self.gmail is None:
            return {"ok": False, "error": "no Gmail channel configured"}
        if self.stop_file_present() or self.paused():
            return {"ok": False, "error": "halted: STOP or paused"}

        q = query or f"newer_than:{lookback_days}d -in:sent -in:drafts"
        ids = self.gmail.list_messages(q, max_results=max_messages)
        results = []
        for mid in ids:
            if self.stop_file_present() or self.paused():
                return {"ok": False, "error": "halted mid-run: STOP or paused", "results": results}
            try:
                msg = self.gmail.get_message(mid)
            except Exception as exc:                        # noqa: BLE001
                results.append({"message_id": mid, "error": str(exc)})
                continue
            if self.stop_file_present() or self.paused():
                return {"ok": False, "error": "halted mid-run: STOP or paused", "results": results}
            if msg.from_addr.lower() == (self.cfg.account_email or "").lower():
                continue
            try:
                res = self.process_message(msg)
            except Exception as exc:                        # noqa: BLE001
                results.append({"message_id": mid, "error": str(exc)})
                continue
            results.append(res.to_dict())

        kv_set(self.conn, "last_run_at", str(self.clock()))
        return {"ok": True, "scanned": len(ids), "results": results}
