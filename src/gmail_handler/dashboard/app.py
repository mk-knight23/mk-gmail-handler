"""Lightweight dashboard — standard library only, bound to localhost.

Read-only views plus three operator switches (pause/resume, mode, approvals).
Deliberately not a web framework: fewer moving parts to break at 3am.
"""

from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ..db import connect, kv_get, kv_set, audit

STATIC = Path(__file__).resolve().parent / "static"


def _summary(conn) -> dict:
    from ..ingest import awaiting_reply_threads

    q = lambda sql, *a: conn.execute(sql, a).fetchone()["c"]  # noqa: E731
    return {
        "applications_total": q("SELECT COUNT(*) c FROM applications"),
        # Only *confirmed* submissions — uncertain results are not counted.
        "applications_submitted": q(
            "SELECT COUNT(*) c FROM applications WHERE status IN ('submitted','applied')"),
        # Genuine recruiter responses only — automated acknowledgements,
        # spam and unrelated mail are not recruiter replies.
        "recruiter_responses": q(
            "SELECT COUNT(DISTINCT thread_id) c FROM messages "
            "WHERE direction='in' AND category IS NOT NULL "
            "AND category NOT IN ('application_acknowledgement','spam','unrelated')"),
        "positive_responses": q(
            "SELECT COUNT(*) c FROM messages WHERE category IN "
            "('positive_response','recruiter_interest')"),
        "interview_invitations": q(
            "SELECT COUNT(*) c FROM messages WHERE category IN "
            "('interview_invitation','interview_scheduling')"),
        "interviews_confirmed": q(
            "SELECT COUNT(*) c FROM messages WHERE category='interview_confirmation'"),
        "assessments": q("SELECT COUNT(*) c FROM assessments"),
        "offers": q("SELECT COUNT(*) c FROM offers"),
        "rejections": q("SELECT COUNT(*) c FROM messages WHERE category='rejection'"),
        "followups_due": len(awaiting_reply_threads(conn)),
        "awaiting_reply": len(awaiting_reply_threads(conn)),
        "needs_approval": q(
            "SELECT COUNT(*) c FROM approvals WHERE resolved_at IS NULL"),
        "failures": q(
            "SELECT COUNT(*) c FROM decisions WHERE status LIKE '%fail%'"),
        "sends": q("SELECT COUNT(*) c FROM send_ledger"),
        "response_rate": round(
            100.0 * (q("SELECT COUNT(DISTINCT thread_id) c FROM messages "
                       "WHERE direction='in' AND category IS NOT NULL "
                       "AND category NOT IN ('application_acknowledgement','spam','unrelated')")
                     or 0) / max(1, q("SELECT COUNT(*) c FROM applications "
                                      "WHERE status IN ('submitted','applied')")),
            1),
        "interview_rate": round(
            100.0 * (q("SELECT COUNT(*) c FROM messages WHERE category IN "
                       "('interview_invitation','interview_scheduling')") or 0)
            / max(1, q("SELECT COUNT(DISTINCT thread_id) c FROM messages "
                       "WHERE direction='in' AND category IS NOT NULL "
                       "AND category NOT IN ('application_acknowledgement','spam','unrelated')")), 1),
        "paused": kv_get(conn, "paused", "0") == "1",
        "mode": kv_get(conn, "mode_override", "") or "",
        "last_run": kv_get(conn, "last_run_at", ""),
    }


def _mask(addr: str | None) -> str:
    """Mask an email address for display: p***@domain."""
    if not addr or "@" not in addr:
        return addr or ""
    local, dom = addr.split("@", 1)
    return f"{local[:1]}***@{dom}" if local else f"***@{dom}"


def _iso(ts) -> str:
    import datetime as _dt
    try:
        return _dt.datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M")
    except Exception:                                        # noqa: BLE001
        return ""


def _insights(conn, limit: int = 40) -> dict:
    """Lists behind the headline numbers: replies, interviews, rejections."""
    def rows(sql, *a):
        return [dict(r) for r in conn.execute(sql, a).fetchall()]

    replies = rows(
        "SELECT to_addr, subject, sent_at FROM send_ledger "
        "ORDER BY sent_at DESC LIMIT ?", limit)
    for r in replies:
        r["to"] = _mask(r.pop("to_addr"))
        r["at"] = _iso(r.pop("sent_at"))

    interviews = rows(
        "SELECT from_addr, from_name, subject, received_at, category FROM messages "
        "WHERE category LIKE 'interview%' OR category = 'assessment_invitation' "
        "ORDER BY received_at DESC LIMIT ?", limit)
    for r in interviews:
        r["from"] = _mask(r.pop("from_addr"))
        r["at"] = _iso(r.pop("received_at"))

    rejections = rows(
        "SELECT from_addr, from_name, subject, received_at FROM messages "
        "WHERE category = 'rejection' ORDER BY received_at DESC LIMIT ?", limit)
    for r in rejections:
        r["from"] = _mask(r.pop("from_addr"))
        r["at"] = _iso(r.pop("received_at"))

    categories = rows(
        "SELECT category, COUNT(*) n FROM messages WHERE category IS NOT NULL "
        "GROUP BY category ORDER BY n DESC")

    return {
        "replies": replies,
        "interviews": interviews,
        "rejections": rejections,
        "categories": categories,
        "acknowledged": next(
            (c["n"] for c in categories if c["category"] == "application_acknowledgement"), 0),
        "generated_at": _iso(time.time()),
    }


def _activity(conn, limit: int = 40) -> list[dict]:
    rows = conn.execute(
        """SELECT d.created_at, d.category, d.action, d.status, d.subject,
                  m.from_addr, m.from_name, a.company, a.title
           FROM decisions d
           LEFT JOIN messages m ON m.id = d.message_id
           LEFT JOIN threads t ON t.id = d.thread_id
           LEFT JOIN applications a ON a.id = t.application_id
           ORDER BY d.created_at DESC LIMIT ?""", (limit,)
    ).fetchall()
    return [dict(r) for r in rows]


def _approvals(conn) -> list[dict]:
    rows = conn.execute(
        """SELECT ap.id, ap.reason, ap.created_at, d.id AS decision_id, d.category,
                  d.subject, d.body, m.from_addr, m.from_name, a.company
           FROM approvals ap
           JOIN decisions d ON d.id = ap.decision_id
           LEFT JOIN messages m ON m.id = d.message_id
           LEFT JOIN threads t ON t.id = d.thread_id
           LEFT JOIN applications a ON a.id = t.application_id
           WHERE ap.resolved_at IS NULL ORDER BY ap.created_at DESC"""
    ).fetchall()
    return [dict(r) for r in rows]


def load_or_create_token(cfg) -> str:
    """Shared dashboard secret, stored next to the DB (mode 600, gitignored)."""
    path = Path(cfg.db_path).parent / "dashboard.token"
    try:
        tok = path.read_text(encoding="utf-8").strip()
        if tok:
            return tok
    except FileNotFoundError:
        pass
    tok = secrets.token_urlsafe(24)
    path.write_text(tok, encoding="utf-8")
    os.chmod(path, 0o600)
    return tok


def make_handler(cfg):
    TOKEN = load_or_create_token(cfg)

    class Handler(BaseHTTPRequestHandler):
        server_version = "RecruitDashboard/1.0"

        def log_message(self, fmt, *args):      # quiet by default
            pass

        def _token_ok(self, qs: dict) -> bool:
            supplied = (qs.get("t", [""])[0] or "").strip()
            if not supplied:
                supplied = (self.headers.get("X-Dashboard-Token") or "").strip()
            if not supplied:
                m = re.search(r"(?:^|;\s*)mkgh=([^;]+)", self.headers.get("Cookie") or "")
                if m:
                    supplied = m.group(1).strip()
            return bool(supplied) and hmac.compare_digest(supplied, TOKEN)

        def _csrf_ok(self) -> bool:
            # Require explicit non-simple header or matching X-CSRF-Token on POST.
            tok = (self.headers.get("X-CSRF-Token") or self.headers.get("X-Dashboard-Token") or "").strip()
            if tok and hmac.compare_digest(tok, TOKEN):
                return True
            origin = (self.headers.get("Origin") or "").strip()
            if origin and not re.fullmatch(r"https?://(127\.0\.0\.1|localhost)(:\d+)?", origin):
                return False
            return bool(self.headers.get("X-Requested-With") == "mkgh-dashboard")

        def _send(self, code: int, body: bytes, ctype: str, *, cookie: str = ""):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            if cookie:
                self.send_header("Set-Cookie", cookie)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code: int = 200):
            self._send(code, json.dumps(obj, default=str).encode(), "application/json")

        def do_GET(self):
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)
            if not self._token_ok(qs):
                return self._json({"error": "unauthorized",
                                   "hint": "open /?t=<token> (see data/dashboard.token)"}, 401)
            if path == "/api/health":
                from gmail_handler import __version__
                paused = True
                try:
                    c = connect(cfg.db_path)
                    try:
                        paused = cfg.stop_file.exists() or kv_get(c, "paused", "0") != "0"
                    finally:
                        c.close()
                except Exception:
                    pass
                return self._json({
                    "ok": True,
                    "ts": time.time(),
                    "version": __version__,
                    "paused": paused,
                    "stop_file": cfg.stop_file.exists(),
                })
            if path in ("/report", "/report/"):
                site = Path(cfg.db_path).resolve().parent.parent / "site" / "index.html"
                if not site.exists():
                    return self._json({"error": "report not built yet"}, 404)
                return self._send(200, site.read_text(encoding="utf-8").encode(),
                                  "text/html; charset=utf-8")
            conn = connect(cfg.db_path)
            try:
                if path in ("/", "/index.html"):
                    html = (STATIC / "index.html").read_text(encoding="utf-8")
                    cookie = ""
                    if qs.get("t"):
                        cookie = f"mkgh={TOKEN}; Path=/; HttpOnly; SameSite=Strict"
                    self._send(200, html.encode(), "text/html; charset=utf-8", cookie=cookie)
                elif path == "/api/summary":
                    summary = _summary(conn)
                    summary["paused"] = summary["paused"] or cfg.stop_file.exists()
                    self._json(summary)
                elif path == "/api/activity":
                    self._json(_activity(conn))
                elif path == "/api/insights":
                    self._json(_insights(conn))
                elif path == "/api/approvals":
                    self._json(_approvals(conn))
                else:
                    self._json({"error": "not found"}, 404)
            finally:
                conn.close()

        def do_POST(self):
            parsed = urlparse(self.path)
            path = parsed.path
            if not self._token_ok(parse_qs(parsed.query)):
                return self._json({"error": "unauthorized"}, 401)
            if not self._csrf_ok():
                return self._json({"error": "csrf check failed"}, 403)
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(length) or b"{}")
            conn = connect(cfg.db_path)
            try:
                if path == "/api/control":
                    action = payload.get("action")
                    value = payload.get("value")
                    if cfg.stop_file.exists() and (
                        action == "resume" or (action == "mode" and value == "send")
                    ):
                        return self._json({"error": "STOP is active"}, 409)
                    if action == "pause":
                        kv_set(conn, "paused", "1")
                    elif action == "resume":
                        kv_set(conn, "paused", "0")
                    elif action == "mode":
                        if value not in ("dry_run", "draft", "send"):
                            return self._json({"error": "bad mode"}, 400)
                        kv_set(conn, "mode_override", value)
                    else:
                        return self._json({"error": "bad action"}, 400)
                    audit(conn, "dashboard", action, str(value or ""))
                    return self._json({"ok": True, "action": action})
                if path == "/api/approvals/resolve":
                    did = payload.get("decision_id")
                    resolution = payload.get("resolution")
                    if resolution not in ("approve", "reject"):
                        return self._json({"error": "bad resolution"}, 400)
                    conn.execute(
                        "UPDATE approvals SET resolved_at=?, resolution=?, resolved_by=? "
                        "WHERE decision_id=?", (time.time(), resolution, "dashboard", did))
                    conn.execute(
                        "UPDATE decisions SET status=?, updated_at=? WHERE id=?",
                        ("approved_pending_send" if resolution == "approve" else "rejected",
                         time.time(), did))
                    audit(conn, "dashboard", f"approval_{resolution}", str(did))
                    return self._json({"ok": True, "decision_id": did,
                                       "resolution": resolution,
                                       "note": "Approve marks intent; sending is done by "
                                               "`mk_gmail_handler.py approvals approve <id>`"})
                return self._json({"error": "not found"}, 404)
            finally:
                conn.close()

    return Handler


def serve(cfg, host: str = "127.0.0.1", port: int = 8797) -> None:
    if host not in {"127.0.0.1", "localhost"}:
        raise ValueError("Dashboard requires a loopback host")
    httpd = ThreadingHTTPServer((host, port), make_handler(cfg))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        httpd.shutdown()
