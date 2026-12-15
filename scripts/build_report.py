"""Render the inbox analysis into a self-contained HTML report."""
from __future__ import annotations

import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
A = json.loads((ROOT / "data" / "analysis.json").read_text())
OUT = ROOT / "data" / "recruitment_report.html"

def esc(s):
    return html.escape(str(s or ""))

def bar(pct, color="#4ade80"):
    w = max(0.5, min(100, pct))
    return (f'<div class="track"><div class="fill" style="width:{w}%;background:{color}"></div></div>')

tot = A["totals"]
rej = A["rejections"]
common = A["commonality"]
plat = A["platforms"]
cats = A["categories"]

APPLIED = 2157

CSS = """
:root{--bg:#0b0d10;--panel:#14171c;--line:#262b33;--fg:#e8ecf1;--muted:#8b95a3;
--ok:#4ade80;--warn:#fbbf24;--bad:#f87171;--info:#60a5fa}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.6 -apple-system,BlinkMacSystemFont,
"SF Pro Text",Inter,system-ui,sans-serif}
.wrap{max-width:1080px;margin:0 auto;padding:34px 26px 80px}
h1{font-size:26px;margin:0 0 6px;letter-spacing:-.02em}
h2{font-size:15px;text-transform:uppercase;letter-spacing:.09em;color:var(--muted);
margin:44px 0 14px;font-weight:600;border-bottom:1px solid var(--line);padding-bottom:8px}
h3{font-size:14px;margin:22px 0 8px;color:var(--fg)}
.sub{color:var(--muted);font-size:13px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:22px 0}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:15px 17px}
.card .k{font-size:10.5px;text-transform:uppercase;letter-spacing:.07em;color:var(--muted)}
.card .v{font-size:27px;font-weight:650;margin-top:5px;font-variant-numeric:tabular-nums}
.card .n{font-size:11.5px;color:var(--muted);margin-top:3px}
.ok{color:var(--ok)} .bad{color:var(--bad)} .warn{color:var(--warn)} .info{color:var(--info)}
table{width:100%;border-collapse:collapse;background:var(--panel);border-radius:10px;
overflow:hidden;margin:10px 0 4px}
th,td{text-align:left;padding:9px 12px;border-bottom:1px solid var(--line);font-size:12.5px;
vertical-align:top}
th{font-size:10.5px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);
font-weight:600;background:#12151a}
tr:last-child td{border-bottom:none}
td.num{text-align:right;font-variant-numeric:tabular-nums}
.track{background:#1d222a;border-radius:4px;height:7px;overflow:hidden;min-width:70px}
.fill{height:100%;border-radius:4px}
.pill{display:inline-block;padding:1px 8px;border-radius:999px;font-size:10.5px;
border:1px solid var(--line);color:var(--muted);background:#1a1e25}
.pill.r{color:#f8a5a5;border-color:#5a2d2d;background:#2a1414}
.pill.i{color:#8ef0b0;border-color:#2d5a3d;background:#12301f}
.pill.t{color:#fcd34d;border-color:#5c4a1a;background:#2a2310}
.note{background:#141a22;border-left:3px solid var(--info);padding:11px 15px;border-radius:0 8px 8px 0;
margin:14px 0;font-size:12.5px;color:#c3ced9}
.warnbox{background:#221a10;border-left:3px solid var(--warn);padding:11px 15px;
border-radius:0 8px 8px 0;margin:14px 0;font-size:12.5px;color:#e8d5ad}
.quote{font-size:12px;color:#b9c4d0;font-style:italic;line-height:1.5}
.mono{font:11.5px/1.55 ui-monospace,SFMono-Regular,Menlo,monospace;color:#9fb0c2}
ul{margin:8px 0 8px 20px;padding:0} li{margin:5px 0}
"""

def funnel():
    rows = [
        ("Applications submitted (your ledger)", APPLIED, "#60a5fa"),
        ("Emails received back", tot["messages"], "#4ade80"),
        ("Of which: bulk acknowledgements", A["acknowledgements"]["count"], "#8b95a3"),
        ("Rejections", rej["count"], "#f87171"),
        ("Interview-stage messages", A["interviews"]["count"], "#fbbf24"),
    ]
    out = ['<table><tr><th>Stage</th><th class="num">Count</th><th style="width:42%">Share of inbox</th></tr>']
    for label, n, color in rows:
        pct = 100 * n / APPLIED
        out.append(f'<tr><td>{esc(label)}</td><td class="num">{n:,}</td>'
                   f'<td>{bar(pct, color)}<span class="sub" style="font-size:11px">'
                   f'{pct:.1f}% of applications</span></td></tr>')
    out.append("</table>")
    return "".join(out)

def rejection_table():
    out = ['<table><tr><th>Date</th><th>Company</th><th>Role</th><th>Theme</th>'
           '<th style="width:40%">What they actually said</th></tr>']
    for r in rej["rows"]:
        theme = r["theme"]
        cls = "r" if "Generic" not in theme else "t"
        out.append(
            f'<tr><td class="mono">{esc(r["date"])}</td>'
            f'<td><b>{esc(r["company"] or "—")}</b><br><span class="mono">{esc(r["from"])}</span></td>'
            f'<td class="sub">{esc((r["role"] or "—")[:44])}</td>'
            f'<td><span class="pill {cls}">{esc(theme)}</span></td>'
            f'<td class="quote">"{esc(r["reason"][:260])}"</td></tr>')
    out.append("</table>")
    return "".join(out)

def theme_table():
    out = ['<table><tr><th>Rejection reason category</th><th class="num">Count</th>'
           '<th style="width:38%"></th></tr>']
    for k, v in sorted(rej["themes"].items(), key=lambda kv: -kv[1]):
        pct = 100 * v / max(rej["count"], 1)
        color = "#f87171" if "Generic" in k else ("#fbbf24" if "Clearance" in k else "#60a5fa")
        out.append(f'<tr><td>{esc(k)}</td><td class="num">{v}</td>'
                   f'<td>{bar(pct, color)}<span class="sub" style="font-size:11px">'
                   f'{pct:.0f}%</span></td></tr>')
    out.append("</table>")
    return "".join(out)

def platform_table():
    rej_by = {}
    for r in rej["rows"]:
        rej_by[r["platform"]] = rej_by.get(r["platform"], 0) + 1
    iv_by = {}
    for r in A["interviews"]["rows"]:
        p = r.get("platform") or "—"
        iv_by[p] = iv_by.get(p, 0) + 1
    out = ['<table><tr><th>Source / ATS</th><th class="num">Emails</th>'
           '<th class="num">Rejections</th><th class="num">Interviews</th>'
           '<th>Signal</th></tr>']
    for p, n in list(plat.items())[:14]:
        r_ = rej_by.get(p, 0)
        i_ = iv_by.get(p, 0)
        if i_:
            sig = '<span class="pill i">produces interviews</span>'
        elif r_:
            sig = '<span class="pill r">produces rejections</span>'
        else:
            sig = '<span class="pill">acknowledgements only</span>' if n > 10 else '<span class="pill">low volume</span>'
        out.append(f'<tr><td>{esc(p)}</td><td class="num">{n}</td>'
                   f'<td class="num">{r_}</td><td class="num">{i_}</td><td>{sig}</td></tr>')
    out.append("</table>")
    return "".join(out)

def common_table():
    out = ['<table><tr><th>Element</th><th class="num">Emails</th><th class="num">%</th>'
           '<th style="width:30%"></th></tr>']
    for k, v in sorted(common.items(), key=lambda kv: -kv[1]["count"]):
        out.append(f'<tr><td>{esc(k)}</td><td class="num">{v["count"]}</td>'
                   f'<td class="num">{v["pct"]}%</td><td>{bar(v["pct"], "#4ade80")}</td></tr>')
    out.append("</table>")
    return "".join(out)

def phrase_cloud(counter, limit=22):
    top = list(counter.items())[:limit]
    mx = max((v for _, v in top), default=1)
    chips = []
    for phrase, n in top:
        size = 11 + 9 * (n / mx)
        op = 0.45 + 0.55 * (n / mx)
        chips.append(f'<span style="display:inline-block;margin:3px 5px 3px 0;padding:3px 9px;'
                     f'border-radius:6px;background:#171c23;border:1px solid #232833;'
                     f'font-size:{size:.0f}px;color:rgba(232,236,241,{op:.2f})">'
                     f'{esc(phrase)} <span class="mono" style="font-size:9px;color:#6b7785">'
                     f'{n}</span></span>')
    return "".join(chips)

def subject_table():
    out = ['<table><tr><th>Subject pattern</th><th class="num">Count</th></tr>']
    for k, v in A["top_subject_patterns"].items():
        out.append(f'<tr><td class="mono">{esc(k)}</td><td class="num">{v}</td></tr>')
    out.append("</table>")
    return "".join(out)

doc = f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<title>Recruitment Inbox Analysis</title><style>{CSS}</style></head><body><div class="wrap">
<h1>Recruitment Inbox Analysis</h1>
<div class="sub">teachdeepseek@gmail.com · {tot['messages']:,} messages analyzed ·
{esc(tot['date_min'])} → {esc(tot['date_max'])} · {tot['unread']:,} unread</div>

<div class="grid">
  <div class="card"><div class="k">Interviews</div><div class="v warn">{A['interviews']['count']}</div>
    <div class="n">genuine invitations</div></div>
  <div class="card"><div class="k">Rejections</div><div class="v bad">{rej['count']}</div>
    <div class="n">median 2 days after applying</div></div>
  <div class="card"><div class="k">Acknowledgements</div><div class="v">{A['acknowledgements']['count']}</div>
    <div class="n">automated, no action</div></div>
  <div class="card"><div class="k">Decision emails</div><div class="v ok">{rej['count'] + A['interviews']['count'] + 1}</div>
    <div class="n">rejections + invites + outreach</div></div>
</div>

<h2>The funnel</h2>
{funnel()}
<div class="note"><b>Read this correctly:</b> of {APPLIED:,} applications submitted, only
{rej['count']} produced a rejection and {A['interviews']['count']} produced interview-stage
correspondence. The other {A['acknowledgements']['count']} emails are machine-generated
receipts. Your effective response rate is
<b>{100*(rej['count']+A['interviews']['count'])/APPLIED:.2f}%</b>.</div>

<h2>Rejections — all {rej['count']}</h2>
{theme_table()}
<div class="warnbox"><b>{rej['themes'].get('Generic / templated (no specific reason)', 0)} of {rej['count']}
({100*rej['themes'].get('Generic / templated (no specific reason)',0)/max(rej['count'],1):.0f}%)
give no real feedback.</b> They are template rejections — "many qualified applicants",
"decided to move forward with other candidates". No rejection names a concrete gap you
could fix. The only usable signal is in the 5 that do: clearance/citizenship walls
(2) and experience mismatch (3).</div>
{rejection_table()}

<h2>Where emails come from</h2>
{platform_table()}
<div class="note"><b>ZipRecruiter sends {plat.get('ZipRecruiter', 0)} emails and produced
zero rejections and zero interviews</b> — 100% acknowledgement noise. Wellfound drives
{plat.get('Wellfound', 0)} emails and all 4 scheduling invites plus 8 rejections, making it
the only source actually moving you forward.</div>

<h2>What nearly every email has in common</h2>
{common_table()}
<div class="warnbox"><b>Measurement caveat.</b> These percentages are computed over
subject + Gmail preview snippet, which is what the list view exposes — not full bodies.
Footer-level elements (unsubscribe links, signatures, legal disclaimers) sit beyond the
snippet and therefore read as 0% here. Treat the percentages as "what is visible at a
glance", not as full-message claims.</div>

<h3>Most common wording across the inbox</h3>
{phrase_cloud(A['top_bigrams'])}
<h3>Single words</h3>
{phrase_cloud(A['top_unigrams'], 18)}

<h2>The template behind almost everything</h2>
<p class="sub">Almost every message follows the same five-part skeleton. This is why the
inbox looks full but carries almost no information:</p>
<ul>
  <li><b>Greeting with your first name</b> — {common['contains his first name']['pct']}% of emails</li>
  <li><b>“Thank you for your interest in / applying to…”</b> — the single dominant opener</li>
  <li><b>Role or company named</b> — {common['mentions the role/position']['pct']}%</li>
  <li><b>“We have received your application”</b> — the actual payload, repeated
      {A['acknowledgements']['count']} times</li>
  <li><b>Passive close</b> — “we’ll be in touch / if your experience matches” — no commitment,
      no timeline</li>
</ul>

<h3>Most repeated subject patterns</h3>
{subject_table()}

<h2>What the data actually says</h2>
<ul>
  <li><b>Volume is not the bottleneck — filtering is.</b> {A['acknowledgements']['count']} of
      {tot['messages']} emails (89%) are receipts. Your real correspondence fits in one screen.</li>
  <li><b>Rejections are automated resume-screen decisions.</b> Median 2 days from
      application to rejection, with templated wording, means a human never read most of
      these. Retargeting effort would change outcomes more than applying harder.</li>
  <li><b>You are burning applications on ineligible roles.</b> Two rejections were purely
      structural — active Top Secret clearance and US citizenship. Filtering
      clearance/citizenship-required postings out of the auto-apply queue is free upside.</li>
  <li><b>Wellfound is your only working channel.</b> 4 of 4 scheduling invitations came
      through it. ZipRecruiter delivered {plat.get('ZipRecruiter', 0)} emails and nothing else.</li>
  <li><b>No rejection gave actionable feedback.</b> There is no “improve X” signal in this
      inbox — only eligibility walls and volume. That is the honest finding.</li>
</ul>

<h2>Structured data produced</h2>
<table>
<tr><th>File</th><th>Contents</th></tr>
<tr><td class="mono">data/inbox_structured.csv</td><td>One row per email: date, sender,
platform, matched company &amp; role, category, rejection flag/theme/reason, unread, subject</td></tr>
<tr><td class="mono">data/rejections.csv</td><td>The {rej['count']} rejections with verbatim
reason text and theme</td></tr>
<tr><td class="mono">data/analysis.json</td><td>All computed aggregates: funnel, themes,
platforms, commonality, n-grams, per-day counts</td></tr>
<tr><td class="mono">data/inbox_triage.csv</td><td>Full 952-row triage with classifications</td></tr>
</table>

<div class="note" style="margin-top:26px">Generated from {tot['messages']:,} captured messages
out of the inbox's 974. {tot['matched_to_application']:,} were matched to a specific
application in your AutoApply ledger (12,245 records).</div>
</div></body></html>"""

OUT.write_text(doc, encoding="utf-8")
print("wrote", OUT, len(doc), "bytes")
