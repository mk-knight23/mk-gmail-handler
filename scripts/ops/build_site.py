"""Build the static public report site (GitHub Pages).

Reads the local SQLite database and writes a self-contained white/gold
`site/index.html` with the data embedded — no backend, no API calls.

    ./.venv/bin/python scripts/ops/build_site.py

Addresses are masked by the dashboard helpers; nothing here exposes a full
email address.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from gmail_handler.config import load_config  # noqa: E402
from gmail_handler.db import init_db  # noqa: E402
from gmail_handler.dashboard.app import _insights, _summary  # noqa: E402

TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MK Gmail Handler — AI-Powered Recruitment Communication</title>
<meta name="description" content="MK Gmail Handler — AI-powered recruitment email automation agent: recruitment email classification, contextual recruiter replies, follow-ups, resume attachments and interview scheduling.">
<meta name="keywords" content="AI email automation, recruitment automation, Gmail agent, AI agent, email classification, recruiter replies, interview scheduling, Python, Gemini, Claude, agentic AI">
<meta name="author" content="Kazi Musharraf">
<link rel="canonical" href="https://mk-knight23.github.io/mk-gmail-handler/">
<meta property="og:type" content="website">
<meta property="og:title" content="MK Gmail Handler — AI-Powered Recruitment Communication">
<meta property="og:description" content="AI-powered recruitment email automation: classification, contextual recruiter replies, follow-ups and interview scheduling.">
<meta property="og:url" content="https://mk-knight23.github.io/mk-gmail-handler/">
<meta property="og:site_name" content="MK Gmail Handler">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="MK Gmail Handler — AI-Powered Recruitment Communication">
<meta name="twitter:description" content="AI-powered recruitment email automation: classification, contextual recruiter replies, follow-ups and interview scheduling.">
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "SoftwareApplication",
  "name": "MK Gmail Handler",
  "applicationCategory": "BusinessApplication",
  "operatingSystem": "macOS",
  "description": "AI-powered recruitment email automation agent for intelligent inbox management, contextual recruiter replies, follow-ups and interview scheduling.",
  "url": "https://mk-knight23.github.io/mk-gmail-handler/",
  "softwareVersion": "__VERSION__",
  "codeRepository": "https://github.com/mk-knight23/mk-gmail-handler",
  "author": {"@type": "Person", "name": "Kazi Musharraf", "url": "https://mkazi.live/"},
  "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"}
}
</script>
<style>
  :root{--gold:#c9a227;--gold-2:#d4af37;--gold-deep:#8c6d1f;--ink:#1f1b10;--muted:#7a7260;
        --line:#e8dfc7;--bg:#fff;--cream:#fbf7ea;--soft:#fdf6e3}
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--ink);
       font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
  header{padding:28px 32px 22px;border-bottom:2px solid var(--gold);
         background:linear-gradient(180deg,#fffdf6,#fff)}
  h1{margin:0;font-family:Georgia,"Times New Roman",serif;font-weight:600;font-size:30px;letter-spacing:.4px}
  #sub{display:block;color:var(--muted);font-size:13px;margin-top:6px}
  main{padding:24px 32px 56px;max-width:1280px;margin:0 auto}
  .kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:14px;margin:6px 0 28px}
  .kpi{border:1px solid var(--line);border-radius:14px;padding:16px 18px;background:var(--cream)}
  .kpi .k{font-size:12px;text-transform:uppercase;letter-spacing:.7px;color:var(--muted)}
  .kpi .v{font-size:28px;font-weight:700;font-family:Georgia,serif;color:var(--gold-deep);margin-top:4px}
  .kpi.hot{background:var(--soft);border-color:var(--gold-2)}
  .kpi.bad{background:#fdf0ee;border-color:#e0a59b}.kpi.bad .v{color:#a3412f}
  section{margin:26px 0}
  h2{font-family:Georgia,serif;font-weight:600;font-size:19px;margin:0 0 10px;padding-bottom:6px;
     border-bottom:1px solid var(--line)}
  h2 small{font-weight:400;color:var(--muted);font-size:13px;margin-left:8px}
  table{width:100%;border-collapse:collapse;font-size:14px}
  th{text-align:left;color:var(--muted);font-weight:600;font-size:12px;text-transform:uppercase;
     letter-spacing:.6px;padding:6px 10px;border-bottom:1px solid var(--line)}
  td{padding:8px 10px;border-bottom:1px solid #f1ecdc;vertical-align:top}
  tr:hover td{background:#fffdf2}
  .pill{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;background:#f3ecd5;
        color:var(--gold-deep);border:1px solid var(--line)}
  .pill.interview{background:#fff3c4;border-color:var(--gold-2)}
  .muted{color:var(--muted)}
  .grid2{display:grid;grid-template-columns:1fr 1fr;gap:22px}
  @media (max-width:900px){.grid2{grid-template-columns:1fr}}
  .bar{height:8px;background:#f3ecd5;border-radius:6px;overflow:hidden;margin-top:4px}
  .bar span{display:block;height:100%;background:var(--gold-2)}
  footer{padding:16px 32px;color:var(--muted);font-size:12px;border-top:1px solid var(--line)}
</style>
</head>
<body>
<header>
  <h1>MK Gmail Handler <span style="font-size:14px;font-weight:400;color:var(--gold-deep);vertical-align:middle">v__VERSION__</span></h1>
  <span id="sub">AI-Powered Recruitment Communication · report generated __GENERATED__</span>
</header>
<main>
  <section class="intro">
    <p><strong>MK Gmail Handler</strong> is an AI-powered recruitment email automation agent.
    It monitors Gmail continuously, classifies every recruiter message into one of 24
    recruitment categories, matches it to the exact job application you submitted, answers
    from a verified knowledge base, attaches the right resume, follows up, and coordinates
    interviews — escalating every consequential decision to a human.</p>
    <p class="muted">Workflow: Read → Understand → Match → Reply → Follow up → Schedule → Notify</p>
  </section>
  <section>
    <h2>What it does</h2>
    <div class="grid2">
      <ul>
        <li><strong>Email intelligence</strong> — 24-category deterministic classifier with fraud and prompt-injection detection.</li>
        <li><strong>Application matching</strong> — links each message to the exact application from the MK AutoApply ledger.</li>
        <li><strong>Contextual replies</strong> — short, specific answers from a verified knowledge base (496 rules).</li>
        <li><strong>Resume attachments</strong> — picks the right ATS-safe resume variant for the role.</li>
      </ul>
      <ul>
        <li><strong>Follow-ups</strong> — scheduled cadence, capped at two, stopped after rejection.</li>
        <li><strong>Interview coordination</strong> — proposes time slots and tracks confirmations.</li>
        <li><strong>Safety</strong> — every send passes one policy gate; duplicate sends blocked.</li>
        <li><strong>Human approval</strong> — salary, offers and commitments escalate to the owner.</li>
      </ul>
    </div>
  </section>
  <section>
    <h2>How it works &amp; technology</h2>
    <p class="muted">Python 3.11+ · SQLite · Playwright (browser Gmail over CDP) · Gmail API (OAuth) ·
    Google Calendar · YAML config · local SQLite analytics dashboard · GitHub Pages report ·
    launchd schedulers. The engine is lightweight: one repository, one database, no framework.</p>
  </section>
  <div class="kpis" id="kpis"></div>
  <section><h2>Conversion funnel</h2><div id="funnel"></div></section>
  <section><h2>Interviews &amp; assessments <small id="n-i"></small></h2>
    <table id="t-i"><thead><tr><th>Subject</th><th>Type</th><th>When</th></tr></thead><tbody></tbody></table></section>
  <section><h2>Replies sent <small id="n-r"></small></h2>
    <table id="t-r"><thead><tr><th>Subject</th><th>When</th></tr></thead><tbody></tbody></table></section>
  <div class="grid2">
    <section><h2>Rejections received <small id="n-j"></small></h2>
      <table id="t-j"><thead><tr><th>Subject</th><th>When</th></tr></thead><tbody></tbody></table></section>
    <section><h2>Inbox breakdown <small id="n-c"></small></h2><div id="cats"></div></section>
  </div>
</main>
<footer>
  <p><strong>MK Gmail Handler v__VERSION__</strong> — AI-Powered Recruitment Communication — by
  <a href="https://mkazi.live/" style="color:var(--gold-deep)">Kazi Musharraf</a> ·
  <a href="https://github.com/mk-knight23/mk-gmail-handler" style="color:var(--gold-deep)">GitHub</a> ·
  <a href="https://www.linkedin.com/in/kazi-musharraf/" style="color:var(--gold-deep)">LinkedIn</a></p>
  <p>Release history: <strong>v1.0.0</strong> — Synchronized Product Baseline (15 Dec 2026) ·
  prior development 0.1.0 → 0.12.0. Static sanitized snapshot · addresses masked.</p>
</footer>
<script>
const DATA = __DATA__;
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function kpi(k,v,cls){return `<div class="kpi ${cls||''}"><div class="k">${esc(k)}</div><div class="v">${v==null?'—':esc(v)}</div></div>`;}
function rows(id, list, cols){
  $(id+' tbody').innerHTML = list.length
    ? list.map(r => `<tr>${cols.map(c => `<td>${c(r)}</td>`).join('')}</tr>`).join('')
    : `<tr><td colspan="${cols.length}" class="muted">nothing yet</td></tr>`;
}
const S = DATA.summary, I = DATA.insights;
$('#kpis').innerHTML = [
  kpi('Applications', S.applications_submitted),
  kpi('Recruiter replies', S.recruiter_responses),
  kpi('Interviews', S.interview_invitations, 'hot'),
  kpi('Replies sent', S.sends, 'hot'),
  kpi('Rejections', S.rejections, 'bad'),
  kpi('Awaiting reply', S.awaiting_reply),
  kpi('Reply rate', (S.response_rate||0)+'%'),
].join('');
$('#n-i').textContent = `(${I.interviews.length})`;
rows('#t-i', I.interviews, [r=>esc(r.subject||''),
  r=>`<span class="pill interview">${esc(r.category||'')}</span>`, r=>`<span class="muted">${esc(r.at)}</span>`]);
$('#n-r').textContent = `(${I.replies.length})`;
rows('#t-r', I.replies, [r=>esc(r.subject||''), r=>`<span class="muted">${esc(r.at)}</span>`]);
$('#n-j').textContent = `(${I.rejections.length})`;
rows('#t-j', I.rejections, [r=>esc(r.subject||''), r=>`<span class="muted">${esc(r.at)}</span>`]);
const F = [['Applications submitted', S.applications_submitted, ''],
  ['Recruiter replies', S.recruiter_responses, (S.response_rate||0)+'% of applications'],
  ['Interview invitations', S.interview_invitations, (S.interview_rate||0)+'% of replies'],
  ['Replies sent by agent', S.sends, 'outbound']];
const fmax = Math.max(1, ...F.map(r=>r[1]||0));
$('#funnel').innerHTML = F.map(([k,v,sub])=>`<div style="margin:10px 0">
  <div style="display:flex;justify-content:space-between;font-size:14px"><span>${esc(k)} <span class="muted" style="font-size:12px">${esc(sub)}</span></span>
  <strong style="color:var(--gold-deep)">${v==null?'—':esc(v)}</strong></div>
  <div class="bar" style="height:10px"><span style="width:${Math.round((v||0)/fmax*100)}%"></span></div></div>`).join('');
const cats = I.categories||[], max = Math.max(1,...cats.map(c=>c.n));
$('#n-c').textContent = `(${I.acknowledged} acknowledgements)`;
$('#cats').innerHTML = cats.slice(0,10).map(c=>`<div style="margin:6px 0">
  <div style="display:flex;justify-content:space-between;font-size:13px"><span>${esc(c.category)}</span><span class="muted">${c.n}</span></div>
  <div class="bar"><span style="width:${Math.round(c.n/max*100)}%"></span></div></div>`).join('') || '<span class="muted">no data</span>';
</script>
</body>
</html>
"""


def main() -> int:
    cfg = load_config(reload=True)
    conn = init_db(cfg.db_path)
    summary = _summary(conn)
    insights = _insights(conn)

    # Public report: never publish recruiter identities OR raw email subjects.
    safe_insights = {
        "generated_at": insights.get("generated_at", ""),
        "acknowledged": insights.get("acknowledged", 0),
        "categories": list(insights.get("categories") or []),
        "interviews": [
            {"category": row.get("category", ""), "at": row.get("at", ""), "subject": "[redacted]"}
            for row in insights.get("interviews", [])
        ],
        "replies": [
            {"at": row.get("at", ""), "subject": "[redacted]"}
            for row in insights.get("replies", [])
        ],
        "rejections": [
            {"at": row.get("at", ""), "subject": "[redacted]"}
            for row in insights.get("rejections", [])
        ],
    }

    payload = {"summary": summary, "insights": safe_insights}
    from gmail_handler import __version__ as _version

    # Prevent </script> breakouts when embedding JSON in HTML <script>.
    safe_json = json.dumps(payload, default=str).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    html = TEMPLATE.replace("__DATA__", safe_json)
    html = html.replace("__GENERATED__", str(safe_insights.get("generated_at", "")))
    html = html.replace("__VERSION__", _version)

    out = ROOT / "site" / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    (out.parent / ".nojekyll").write_text("", encoding="utf-8")

    # GitHub Pages serves this repo from /docs — keep a copy there.
    docs_out = ROOT / "docs" / "index.html"
    docs_out.parent.mkdir(parents=True, exist_ok=True)
    docs_out.write_text(html, encoding="utf-8")
    (ROOT / "docs" / ".nojekyll").write_text("", encoding="utf-8")

    # SEO: robots.txt + sitemap.xml next to the page
    page_url = "https://mk-knight23.github.io/mk-gmail-handler/"
    robots = ("User-agent: *\nAllow: /\n\nSitemap: " + page_url + "sitemap.xml\n")
    sitemap = ('<?xml version="1.0" encoding="UTF-8"?>\n'
               '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
               '  <url><loc>' + page_url + '</loc>'
               '<lastmod>' + str(insights.get("generated_at", ""))[:10] + '</lastmod>'
               '<changefreq>daily</changefreq><priority>1.0</priority></url>\n'
               '</urlset>\n')
    for d in (ROOT / "site", ROOT / "docs"):
        (d / "robots.txt").write_text(robots, encoding="utf-8")
        (d / "sitemap.xml").write_text(sitemap, encoding="utf-8")

    print(f"site written: {out} ({len(html)} bytes)")
    print(f"  applications={summary['applications_submitted']} replies={summary['sends']} "
          f"interviews={summary['interview_invitations']} rejections={summary['rejections']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
