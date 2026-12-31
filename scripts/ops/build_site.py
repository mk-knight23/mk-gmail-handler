"""Generate aggregate-only HTML from one read-only Handler snapshot."""
from __future__ import annotations

import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from gmail_handler import __version__  # noqa: E402
from gmail_handler.config import load_config  # noqa: E402


def snapshot(conn):
    """Only integer results and static labels may cross the publication boundary."""
    conn.execute("BEGIN")
    def count(query):
        return int(conn.execute("SELECT count(*) FROM " + query).fetchone()[0])

    return {
        "Mailbox records": {
            "Stored messages": count("messages"),
            "Conversation threads": count("threads"),
            "Threads linked to an application": count("threads WHERE application_id IS NOT NULL"),
            "Imported application records": count("applications"),
        },
        "Conversation funnel": {
            "Threads with incoming mail": count("threads t WHERE EXISTS (SELECT 1 FROM messages m WHERE m.thread_id=t.id AND m.direction='in')"),
            "Linked to an imported application": count("threads t WHERE t.application_id IS NOT NULL AND EXISTS (SELECT 1 FROM messages m WHERE m.thread_id=t.id AND m.direction='in')"),
            "Linked and flagged for interview activity": count("threads t WHERE t.application_id IS NOT NULL AND EXISTS (SELECT 1 FROM messages m WHERE m.thread_id=t.id AND m.direction='in' AND m.category IN ('interview_invitation','interview_scheduling'))"),
        },
        "Inbound classifications": {
            "Application acknowledgements": count("messages WHERE direction='in' AND category='application_acknowledgement'"),
            "Recruiter interest or positive responses": count("messages WHERE direction='in' AND category IN ('recruiter_interest','positive_response')"),
            "Interview invitations or scheduling": count("messages WHERE direction='in' AND category IN ('interview_invitation','interview_scheduling')"),
            "Rejections": count("messages WHERE direction='in' AND category='rejection'"),
        },
        "Outbound evidence": {
            "Recorded sends": count("send_ledger"),
            "Records with a Gmail message ID": count("send_ledger WHERE trim(coalesce(gmail_message_id,''))<>''"),
            "Records missing a Gmail message ID": count("send_ledger WHERE trim(coalesce(gmail_message_id,''))=''"),
            "Decisions marked sent": count("decisions WHERE status='sent'"),
            "Send records linked to failed decisions": count("send_ledger l JOIN decisions d ON d.id=l.decision_id WHERE d.status='failed'"),
        },
    }


def render(groups, stamp):
    notes = [
        "Counts cover the local archive. Imported applications can include historical records.",
        "Each step narrows the same set of conversations. A thread counts once per step, even when it contains several messages.",
        "Labels describe individual messages. An invitation or scheduling email does not establish a booked interview.",
        "A ledger entry or message ID alone cannot confirm delivery. Conflicting records require review.",
    ]
    sections = []
    for number, ((name, metrics), note) in enumerate(zip(groups.items(), notes, strict=True), 1):
        rows = "".join(f"<div><dt>{label}</dt><dd>{value:,}</dd></div>" for label, value in metrics.items())
        if name == "Conversation funnel":
            total = max(1, next(iter(metrics.values())))
            rows = "".join(
                f'<div class="step"><dt>{label}</dt><dd>{value:,}</dd>'
                f'<span aria-hidden="true" style="width:{100 * value / total:.3f}%"></span></div>'
                for label, value in metrics.items()
            )
        sections.append(f'<section><header><small>0{number}</small><h2>{name}</h2><p>{note}</p></header><dl>{rows}</dl></section>')
    return """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>MK Gmail Handler · Recruitment mail report</title>
<style>
*{box-sizing:border-box}body{background:#faf9f4;color:#172d28;margin:auto;width:min(90%,1000px);font:16px/1.5 system-ui,sans-serif}
nav,dl div{display:flex;justify-content:space-between;align-items:center;gap:1em}
nav{padding:24px 0;border-bottom:2px solid}nav b{letter-spacing:.05em}small{font:600 14px monospace;color:#865d16}
h1,h2{font-family:Georgia,serif;font-weight:400;line-height:1.08;letter-spacing:-.03em}
h1{font-size:clamp(42px,6vw,72px);margin:52px 0 12px}h2{font-size:32px;margin:10px 0}
p,footer{color:#465d57;margin:0}section{display:grid;grid-template-columns:2fr 3fr;gap:8%;padding:38px 0;border-top:1px solid #b8c4bd}
main{margin-top:38px}dl,dd{margin:0}dl div{border-bottom:1px solid #d6dad1;padding:8px 0}dd{font:600 24px/1.35 system-ui;font-variant-numeric:tabular-nums}
footer{border-top:2px solid;padding:24px 0 48px} @media(max-width:680px){section{display:block}dl{margin-top:16px}nav{font-size:14px}}
nav{flex-wrap:wrap}nav b{margin-right:auto}a{color:#185a49;text-underline-offset:4px;font-weight:600}
.step{position:relative;padding:12px 0 18px;margin-bottom:8px}.step span{height:6px;background:#25725d;position:absolute;bottom:0;left:0}
.intro{max-width:68ch;font-size:18px;margin-top:24px}.flow p+p{margin-top:14px}strong{color:#172d28}
@media(max-width:560px){nav b{flex-basis:100%}.flow header{margin-bottom:16px}nav{gap:12px}}
</style></head><body>
""" + f"""<nav><b>MK Gmail Handler</b><a href="https://mk-careers.vercel.app/">Careers</a><a href="https://mk-knight23.github.io/mk-autoapply/">MK AutoApply</a><small>v{escape(__version__)}</small></nav>
<h1>Recruitment mail report</h1><p>Local snapshot generated {stamp} UTC</p>
<p class="intro">MK Gmail Handler helps candidates track recruiter conversations after they apply. It groups replies by thread, links them to job applications and flags messages that need attention.</p>
<main><section class="flow"><header><small>MK Gmail Handler</small><h2>How it works</h2></header>
<article><p><strong>Classify the inbox.</strong> The handler separates routine acknowledgements from requests, interview messages and rejections.</p>
<p><strong>Find the application.</strong> It compares sender and company details with records imported from MK AutoApply. Uncertain matches need review.</p>
<p><strong>Review replies.</strong> Policy checks guide drafting and escalation. A local send ledger keeps outbound records separate from evidence of delivery.</p></article></section>
{''.join(sections)}</main>
<footer>Aggregate counts only. The report excludes names, addresses, subjects and message content.</footer>
</body></html>
"""


def main() -> int:
    cfg = load_config(reload=True)
    with closing(sqlite3.connect(cfg.db_path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        groups = snapshot(conn)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    html = render(groups, stamp)
    url = "https://mk-knight23.github.io/mk-gmail-handler/"
    for directory in (ROOT / "site", ROOT / "docs"):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "index.html").write_text(html, encoding="utf-8")
        (directory / ".nojekyll").touch()
        (directory / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {url}sitemap.xml\n")
        (directory / "sitemap.xml").write_text(
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>{url}</loc>'
            f'<lastmod>{stamp[:10]}</lastmod></url></urlset>\n')
    print("Aggregate report generated", stamp, "UTC")
    return 0


if __name__ == "__main__":
    sys.exit(main())
