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
<title>MK Gmail Handler — recruitment report</title>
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
  <h1>MK Gmail Handler</h1>
  <span id="sub">Recruitment communication report · generated __GENERATED__</span>
</header>
<main>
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
<footer>MK Gmail Handler · static snapshot · addresses masked · <a href="https://mkazi.live/" style="color:var(--gold-deep)">mkazi.live</a></footer>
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

    # Public report: never publish recruiter identities (names or addresses).
    for bucket in ("replies", "interviews", "rejections"):
        for row in insights.get(bucket, []):
            row.pop("from", None)
            row.pop("from_name", None)
            row.pop("to", None)

    payload = {"summary": summary, "insights": insights}
    html = TEMPLATE.replace("__DATA__", json.dumps(payload, default=str))
    html = html.replace("__GENERATED__", str(insights.get("generated_at", "")))

    out = ROOT / "site" / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    (out.parent / ".nojekyll").write_text("", encoding="utf-8")

    # GitHub Pages serves this repo from /docs — keep a copy there.
    docs_out = ROOT / "docs" / "index.html"
    docs_out.write_text(html, encoding="utf-8")
    (ROOT / "docs" / ".nojekyll").write_text("", encoding="utf-8")

    print(f"site written: {out} ({len(html)} bytes)")
    print(f"  applications={summary['applications_submitted']} replies={summary['sends']} "
          f"interviews={summary['interview_invitations']} rejections={summary['rejections']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
