"""Operator CLI.

Everything the human needs: authorize, run, pause, inspect, approve, override.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

from . import followup, reconcile
from .config import load_config, PROJECT_ROOT
from .db import audit, init_db, kv_get, kv_set
from .knowledge import KnowledgeBase
from .matching import import_ledger
from .notify import Notifier
from .pipeline import Processor


# --------------------------------------------------------------------- wiring
def build_components(cfg, conn, *, with_google: bool = True, notifier=None):
    kb = KnowledgeBase(cfg.profile_json_path, cfg.answers_json_path,
                       cfg.resume_verified_path)
    gmail = calendar = None
    if with_google:
        from .google.auth import GoogleAuth
        auth = GoogleAuth(
            PROJECT_ROOT / "google_client_secret.json",
            cfg.root / "data" / "google_token.enc",
            cfg.root / "data" / "oauth_pending.json",
        )
        if auth.is_authenticated():
            creds = auth.credentials()
            from .google.cal import CalendarChannel
            from .google.gmail import GmailChannel
            gmail = GmailChannel(creds, can_send=lambda: reconcile.send_enabled(conn, cfg))
            if not cfg.account_email or gmail.profile().get("emailAddress", "").lower() != cfg.account_email.lower():
                raise RuntimeError("Gmail account does not match configured mailbox")
            try:
                calendar = CalendarChannel(creds)
            except Exception:
                calendar = None
    if notifier is None:
        notifier = Notifier(cfg.log_dir / "notifications.log",
                            macos_banner=bool(cfg.get("notifications.macos_banner", True)))
    proc = Processor(conn, cfg, kb, gmail=gmail, calendar=calendar, notifier=notifier)
    return proc, kb, gmail, calendar


def _ctx(args):
    cfg = load_config()
    conn = init_db(cfg.db_path)
    return cfg, conn


# --------------------------------------------------------------------- output
def jprint(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


# -------------------------------------------------------------------- commands
def cmd_check(args) -> int:
    cfg, conn = _ctx(args)
    from .google.auth import GoogleAuth, SCOPES
    auth = GoogleAuth(PROJECT_ROOT / "google_client_secret.json",
                      cfg.root / "data" / "google_token.enc",
                      cfg.root / "data" / "oauth_pending.json")
    out = {
        "project": str(PROJECT_ROOT),
        "account": cfg.account_email,
        "mode": kv_get(conn, "mode_override") or cfg.get("mode.default"),
        "paused": cfg.stop_file.exists() or kv_get(conn, "paused", "0") != "0",
        "stop_file": cfg.stop_file.exists(),
        "client_secret_present": auth.has_client_secret(),
        "auth": auth.status(),
        "required_scopes": SCOPES,
        "ledger": {"path": str(cfg.ledger_path), "exists": cfg.ledger_path.exists()},
        "db": str(cfg.db_path),
        "resume_text_present": cfg.resume_verified_path.exists(),
        "applications_in_db": conn.execute(
            "SELECT COUNT(*) c FROM applications").fetchone()["c"],
        "submitted_in_db": conn.execute(
            "SELECT COUNT(*) c FROM applications WHERE status IN "
            "('submitted','applied','unknown_result_after_submit')").fetchone()["c"],
        "messages_seen": conn.execute("SELECT COUNT(*) c FROM messages").fetchone()["c"],
        "pending_approvals": conn.execute(
            "SELECT COUNT(*) c FROM approvals WHERE resolved_at IS NULL").fetchone()["c"],
        "sends_total": conn.execute("SELECT COUNT(*) c FROM send_ledger").fetchone()["c"],
    }
    jprint(out)
    return 0


def cmd_authorize(args) -> int:
    cfg, conn = _ctx(args)
    from .google.auth import AuthError, GoogleAuth
    auth = GoogleAuth(PROJECT_ROOT / "google_client_secret.json",
                      cfg.root / "data" / "google_token.enc",
                      cfg.root / "data" / "oauth_pending.json")

    if args.client_secret:
        src = Path(args.client_secret).expanduser()
        cfg.root.joinpath("google_client_secret.json").write_bytes(src.read_bytes())
        print(f"OK: client secret stored at {PROJECT_ROOT / 'google_client_secret.json'}")
        return 0

    if args.status:
        jprint(auth.status())
        return 0

    if args.revoke:
        auth.revoke()
        print("OK: credentials revoked and token deleted.")
        return 0

    if args.code:
        try:
            res = auth.exchange_code(args.code)
        except AuthError as exc:
            jprint({"status": "error", "error": str(exc)})
            return 2
        jprint(res)
        return 0

    # default: print the authorization URL
    try:
        url = auth.build_auth_url(login_hint=args.login_hint or cfg.account_email)
    except AuthError as exc:
        jprint({"status": "error", "error": str(exc)})
        return 2
    (cfg.root / "data" / "auth_url.txt").write_text(url)
    print(url)
    print("\n(URL also saved to data/auth_url.txt — open it, approve, then paste the "
          "redirected URL back with: mk_gmail_handler.py authorize --code '<url>')\n")
    return 0


def cmd_import_ledger(args) -> int:
    cfg, conn = _ctx(args)
    res = import_ledger(conn, cfg.ledger_path)
    jprint(res)
    return 0 if res.get("ok") else 1


def cmd_run(args) -> int:
    cfg, conn = _ctx(args)
    proc, kb, gmail, cal = build_components(cfg, conn)
    if gmail is None:
        from .google.auth import GoogleAuth
        jprint({"ok": False,
                "error": "Not authenticated. Run `authorize` first.",
                "auth": GoogleAuth(PROJECT_ROOT / "google_client_secret.json",
                                   cfg.root / "data" / "google_token.enc",
                                   cfg.root / "data" / "oauth_pending.json").status()})
        return 2

    if args.loop:
        interval = args.interval
        print(f"Looping every {interval}s. Ctrl-C to stop. STOP file: {cfg.stop_file}")
        while True:
            if cfg.stop_file.exists():
                print("STOP file present — halting loop.")
                break
            res = proc.run_once(lookback_days=args.lookback, max_messages=args.max)
            fu = followup.run_followups(conn, cfg, kb, gmail=gmail)
            print(json.dumps({"scan": res.get("scanned"),
                              "results": len(res.get("results", [])),
                              "followups": len(fu)}, default=str))
            time.sleep(interval)
        return 0

    res = proc.run_once(lookback_days=args.lookback, max_messages=args.max,
                        query=args.query)
    fu = followup.run_followups(conn, cfg, kb, gmail=gmail)
    jprint({"run": res, "followups": fu})
    return 0 if res.get("ok") else 1


def cmd_status(args) -> int:
    cfg, conn = _ctx(args)
    q = lambda sql: conn.execute(sql).fetchone()["c"]  # noqa: E731
    out = {
        "mode": kv_get(conn, "mode_override") or cfg.get("mode.default"),
        "paused": cfg.stop_file.exists() or kv_get(conn, "paused", "0") != "0",
        "last_run_at": kv_get(conn, "last_run_at"),
        "totals": {
            "applications_imported": q("SELECT COUNT(*) c FROM applications"),
            "applications_submitted": q(
                "SELECT COUNT(*) c FROM applications WHERE status IN "
                "('submitted','applied','unknown_result_after_submit')"),
            "messages": q("SELECT COUNT(*) c FROM messages WHERE direction='in'"),
            "threads": q("SELECT COUNT(*) c FROM threads"),
            "sends": q("SELECT COUNT(*) c FROM send_ledger"),
            "pending_approvals": q(
                "SELECT COUNT(*) c FROM approvals WHERE resolved_at IS NULL"),
        },
        "by_category": [dict(r) for r in conn.execute(
            "SELECT category, COUNT(*) n FROM messages WHERE category IS NOT NULL "
            "GROUP BY category ORDER BY n DESC").fetchall()],
        "by_action": [dict(r) for r in conn.execute(
            "SELECT status, COUNT(*) n FROM decisions GROUP BY status ORDER BY n DESC"
        ).fetchall()],
        "recent": [dict(r) for r in conn.execute(
            "SELECT d.created_at, d.category, d.action, d.status, a.company "
            "FROM decisions d LEFT JOIN threads t ON t.id=d.thread_id "
            "LEFT JOIN applications a ON a.id=t.application_id "
            "ORDER BY d.created_at DESC LIMIT 15").fetchall()],
    }
    jprint(out)
    return 0


def cmd_triage(args) -> int:
    """Thread-level triage: what do we owe a reply to?"""
    from .ingest import awaiting_reply_threads

    cfg, conn = _ctx(args)
    q = lambda sql: conn.execute(sql).fetchone()["c"]  # noqa: E731
    awaiting = awaiting_reply_threads(conn, limit=args.limit)
    out = {
        "threads": q("SELECT COUNT(*) c FROM threads"),
        "messages": q("SELECT COUNT(*) c FROM messages"),
        "awaiting_reply": len(awaiting),
        "top": [
            {"counterpart": r["counterpart"], "category": r["category"],
             "subject": (r["subject"] or "")[:80]}
            for r in awaiting
        ],
    }
    jprint(out)
    return 0


def cmd_mode(args) -> int:
    cfg, conn = _ctx(args)
    if not args.value:
        jprint({"mode": kv_get(conn, "mode_override") or cfg.get("mode.default")})
        return 0
    if args.value not in ("dry_run", "draft", "send"):
        print("mode must be one of: dry_run, draft, send", file=sys.stderr)
        return 2
    if args.value == "send" and cfg.stop_file.exists():
        print("STOP is active", file=sys.stderr)
        return 2
    kv_set(conn, "mode_override", args.value)
    audit(conn, "operator", "mode_changed", args.value)
    jprint({"mode": args.value})
    return 0


def cmd_pause(args) -> int:
    cfg, conn = _ctx(args)
    kv_set(conn, "paused", "1")
    audit(conn, "operator", "paused")
    jprint({"paused": True})
    return 0


def cmd_resume(args) -> int:
    cfg, conn = _ctx(args)
    if cfg.stop_file.exists():
        print("STOP is active", file=sys.stderr)
        return 2
    kv_set(conn, "paused", "0")
    audit(conn, "operator", "resumed")
    jprint({"paused": False})
    return 0


def cmd_approvals(args) -> int:
    cfg, conn = _ctx(args)
    if args.action == "list":
        rows = conn.execute(
            """SELECT ap.id, ap.reason, ap.created_at, d.id AS decision_id, d.category,
                      d.action, d.status, d.subject, d.body, m.from_addr, m.from_name,
                      a.company
               FROM approvals ap
               JOIN decisions d ON d.id = ap.decision_id
               LEFT JOIN messages m ON m.id = d.message_id
               LEFT JOIN threads t   ON t.id = d.thread_id
               LEFT JOIN applications a ON a.id = t.application_id
               WHERE ap.resolved_at IS NULL
               ORDER BY ap.created_at DESC"""
        ).fetchall()
        jprint([dict(r) for r in rows])
        return 0

    decision_id = args.decision_id
    row = conn.execute(
        "SELECT d.*, m.from_addr, m.from_name, m.rfc_message_id "
        "FROM decisions d LEFT JOIN messages m ON m.id=d.message_id "
        "WHERE d.id=?", (decision_id,)
    ).fetchone()
    if not row:
        print(f"No decision with id {decision_id}", file=sys.stderr)
        return 2

    if args.action == "show":
        jprint(dict(row))
        return 0

    if args.action == "reject":
        conn.execute("UPDATE approvals SET resolved_at=?, resolution=?, resolved_by=? "
                     "WHERE decision_id=?", (time.time(), "rejected", "operator", decision_id))
        conn.execute("UPDATE decisions SET status='rejected', updated_at=? WHERE id=?",
                     (time.time(), decision_id))
        audit(conn, "operator", "approval_rejected", str(decision_id))
        jprint({"decision_id": decision_id, "status": "rejected"})
        return 0

    if args.action == "approve":
        if not reconcile.send_enabled(conn, cfg):
            print("Send disabled by STOP, pause or mode", file=sys.stderr)
            return 2
        if not conn.execute(
            "SELECT 1 FROM approvals WHERE decision_id=? AND resolved_at IS NULL",
            (decision_id,),
        ).fetchone():
            print("No pending approval", file=sys.stderr)
            return 2
        proc, kb, gmail, cal = build_components(cfg, conn)
        if gmail is None:
            print("Not authenticated — cannot send.", file=sys.stderr)
            return 2
        outcome = reconcile.guarded_send(
            conn,
            gmail,
            cfg=cfg, account=cfg.account_email,
            decision_id=decision_id,
            thread_id=row["thread_id"] or "",
            to_addr=row["from_addr"] or "",
            subject=row["subject"] or "",
            body=row["body"] or "",
            in_reply_to=row["rfc_message_id"] or None,
            references=row["rfc_message_id"] or None,
            now=time.time(),
        )
        if outcome["status"] != "sent":
            audit(conn, "operator", f"approval_send_{outcome['status']}",
                  str(decision_id), {"operation_id": outcome["operation_id"],
                                     "error": outcome.get("error", "")})
            jprint({"decision_id": decision_id, "status": outcome["status"],
                    "operation_id": outcome["operation_id"],
                    "error": outcome.get("error", "")})
            return 1
        try:
            conn.execute(
                "INSERT INTO send_ledger(decision_id, sent_at, to_addr, thread_id,"
                " gmail_message_id, subject, body_hash) VALUES (?,?,?,?,?,?,?)",
                (decision_id, time.time(), row["from_addr"], row["thread_id"],
                 outcome.get("gmail_id", ""), row["subject"],
                 hashlib.sha256((row["body"] or "").encode()).hexdigest()),
            )
        except Exception as exc:                            # noqa: BLE001
            audit(conn, "operator", "ledger_write_failed", str(decision_id),
                  {"error": str(exc), "operation_id": outcome["operation_id"]})
        conn.execute("UPDATE threads SET last_outbound=? WHERE id=?",
                     (time.time(), row["thread_id"]))
        conn.execute("UPDATE approvals SET resolved_at=?, resolution=?, resolved_by=? "
                     "WHERE decision_id=?", (time.time(), "approved", "operator", decision_id))
        conn.execute("UPDATE decisions SET status='sent', updated_at=? WHERE id=?",
                     (time.time(), decision_id))
        audit(conn, "operator", "approval_sent", str(decision_id),
              {"gmail_id": outcome.get("gmail_id"), "operation_id": outcome["operation_id"]})
        jprint({"decision_id": decision_id, "status": "sent",
                "gmail_id": outcome.get("gmail_id"),
                "operation_id": outcome["operation_id"]})
        return 0

    print(f"Unknown action {args.action}", file=sys.stderr)
    return 2


def cmd_reconcile(args) -> int:
    """Read-only reconciliation report: local ledger/intents vs Sent evidence."""
    cfg, conn = _ctx(args)
    sent_rows = []
    if getattr(args, "sent_json", None):
        raw = json.loads(Path(args.sent_json).read_text(encoding="utf-8"))
        sent_rows = reconcile.normalize_sent_observations(raw)
    report = reconcile.report_from_db(conn, account=cfg.account_email, sent_rows=sent_rows)
    if getattr(args, "out", None):
        Path(args.out).write_text(json.dumps(report, indent=2, default=str),
                                  encoding="utf-8")
    jprint(report)
    return 0


def cmd_confirm_sent(args) -> int:
    """Resolve an ambiguous send from operator-read Sent-folder evidence (no sending)."""
    cfg, conn = _ctx(args)
    res = reconcile.confirm_sent(conn, args.operation_id, args.gmail_message_id)
    jprint(res)
    return 0 if res.get("ok") else 2


def cmd_followups(args) -> int:
    cfg, conn = _ctx(args)
    proc, kb, gmail, cal = build_components(cfg, conn)
    if args.create:
        res = followup.run_followups(conn, cfg, kb, gmail=gmail)
        jprint(res)
        return 0
    due = followup.threads_due(conn, cfg)
    jprint([{"thread_id": t["id"], "subject": t["subject"],
             "followups_sent": t["followups_sent"]} for t in due])
    return 0


def cmd_dashboard(args) -> int:
    from .dashboard.app import serve
    cfg, conn = _ctx(args)
    host = cfg.get("dashboard.host", "127.0.0.1")
    configured = int(cfg.get("dashboard.port", 8797))
    port = args.port or (8797 if configured == 8787 else configured)
    print(f"Recruitment dashboard on http://{host}:{port}")
    serve(cfg, host=host, port=port)
    return 0


def cmd_test(args) -> int:
    import pytest
    argv = ["-q", str(PROJECT_ROOT / "tests")]
    if args.k:
        argv += ["-k", args.k]
    if args.v:
        argv.append("-v")
    return pytest.main(argv)


def cmd_simulate(args) -> int:
    from .simulate import run_simulation
    out = run_simulation(mode=args.mode)
    if args.json:
        jprint(out)
        return 0

    print(f"SIMULATION (mode={out['mode']}) over {out['fixtures']} fixtures")
    print(f"  sent={out['sent']}  drafted={out['drafted']}  "
          f"calendar_events={out['calendar_events']}  "
          f"second_pass_new_outputs={out['second_pass_new_outputs']}")
    print()
    print(f"  {'fixture':<28}{'category':<26}{'conf':>6}  {'intent':<12}{'outcome'}")
    print("  " + "-" * 96)
    for r in out["results"]:
        if "error" in r:
            print(f"  {r['message_id']:<28}ERROR: {r['error']}")
            continue
        print(f"  {r['message_id']:<28}{r['category']:<26}"
              f"{r['confidence']:>6.2f}  {r['action']:<12}{r['status']}")
    if out["outbound_sample"]:
        print()
        print("  --- first outbound message ---")
        s = out["outbound_sample"][0]
        print(f"  To: {s['to']}")
        print(f"  Subject: {s['subject']}")
        for line in s["body"].splitlines():
            print("  | " + line)
    return 0


# ----------------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    from gmail_handler import __version__ as _ver
    p = argparse.ArgumentParser(prog="gmail_handler", description="MK Gmail Handler")
    p.add_argument("--version", action="version", version=f"MK Gmail Handler {_ver}")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("check", help="environment + auth + db readiness")
    sp.set_defaults(func=cmd_check)

    sp = sub.add_parser("authorize", help="Google OAuth: URL, exchange, status, revoke")
    sp.add_argument("--client-secret", help="path to OAuth client_secret.json")
    sp.add_argument("--url", action="store_true", help="print the authorization URL")
    sp.add_argument("--code", help="authorization code or full redirect URL")
    sp.add_argument("--login-hint", help="pre-fill the Google account")
    sp.add_argument("--status", action="store_true")
    sp.add_argument("--revoke", action="store_true")
    sp.set_defaults(func=cmd_authorize)

    sp = sub.add_parser("import-ledger", help="import AutoApply applications.csv")
    sp.set_defaults(func=cmd_import_ledger)

    sp = sub.add_parser("run", help="scan inbox and process")
    sp.add_argument("--once", action="store_true", default=True)
    sp.add_argument("--loop", action="store_true")
    sp.add_argument("--interval", type=int, default=300)
    sp.add_argument("--lookback", type=int, default=3, help="days to scan")
    sp.add_argument("--max", type=int, default=40)
    sp.add_argument("--query", help="override the Gmail search query")
    sp.set_defaults(func=cmd_run)

    sp = sub.add_parser("status", help="counts + recent activity")
    sp.set_defaults(func=cmd_status)

    sp = sub.add_parser("triage", help="thread-level triage: reply owed?")
    sp.add_argument("--limit", type=int, default=20)
    sp.set_defaults(func=cmd_triage)

    sp = sub.add_parser("mode", help="get/set automation mode")
    sp.add_argument("value", nargs="?")
    sp.set_defaults(func=cmd_mode)

    sp = sub.add_parser("pause", help="pause automation")
    sp.set_defaults(func=cmd_pause)

    sp = sub.add_parser("resume", help="resume automation")
    sp.set_defaults(func=cmd_resume)

    sp = sub.add_parser("approvals", help="review pending approvals")
    sp.add_argument("action", choices=["list", "show", "approve", "reject"])
    sp.add_argument("decision_id", nargs="?", type=int)
    sp.set_defaults(func=cmd_approvals)

    sp = sub.add_parser("reconcile", help="read-only sent-evidence reconciliation (no sending)")
    sp.add_argument("--sent-json", help="optional JSON snapshot of Sent-folder observations")
    sp.add_argument("--out", help="optional path to write the JSON report")
    sp.set_defaults(func=cmd_reconcile)

    sp = sub.add_parser("confirm-sent",
                        help="resolve an ambiguous send with an operator-read Sent message id")
    sp.add_argument("--operation-id", required=True, help="send_intents.operation_id (see `mkgh reconcile`)")
    sp.add_argument("--gmail-message-id", required=True, help="message id read from Gmail Sent")
    sp.set_defaults(func=cmd_confirm_sent)

    sp = sub.add_parser("followups", help="show or create follow-ups")
    sp.add_argument("--create", action="store_true")
    sp.set_defaults(func=cmd_followups)

    sp = sub.add_parser("dashboard", help="serve the local dashboard")
    sp.add_argument("--port", type=int)
    sp.set_defaults(func=cmd_dashboard)

    sp = sub.add_parser("test", help="run the test suite")
    sp.add_argument("-k", help="pytest -k expression")
    sp.add_argument("-v", action="store_true")
    sp.set_defaults(func=cmd_test)

    sp = sub.add_parser("simulate", help="offline end-to-end run over email fixtures")
    sp.add_argument("--mode", default="send",
                    choices=["dry_run", "draft", "send"])
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_simulate)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
