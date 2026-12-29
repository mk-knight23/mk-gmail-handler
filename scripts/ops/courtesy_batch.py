"""Owner-directed courtesy replies to un-answered human recruitment mailboxes.

Sends a short professional acknowledgement to every human sender we have not
replied to yet (owner instruction: reply even when not strictly necessary).

Rules kept: never no-reply/ATS robot addresses (bounce risk); never double-send
(checks + writes send_ledger); facts come only from the approved answer bank.

    ./.venv/bin/python scripts/ops/courtesy_batch.py
"""
from __future__ import annotations

import hashlib
import sqlite3
import sys
import time
from pathlib import Path




ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "data" / "recruitment.db"

SIG = ("https://mkazi.live/ · https://github.com/mk-knight23 · "
       "https://www.linkedin.com/in/kazi-musharraf/")
SIGN = "Best,\nKazi Musharraf · AI Engineer"


def ack(greeting: str, role: str | None, company: str | None) -> str:
    r = f" for the {role} role" if role else ""
    c = f" at {company}" if company else ""
    return f"""{greeting}

Thank you for the confirmation — I'm glad my application{r}{c} is in, and I remain interested.

A quick line on me: I'm an AI engineer working on LLM applications, agent systems and automation engineering, based in Pune (IST), and open to remote or international roles.

If anything else is needed from my side — a resume variant, portfolio or availability — just let me know.

{SIGN}
{SIG}"""


# (addr, greeting, role, company) — all un-replied human mailboxes.
TARGETS: list[tuple[str, str, str | None, str | None, str | None]] = [
    ("haley@varstaff.com", "Hi Haley,", None, "Varstaff", None),
    ("rob@rnb-consultancy.com", "Hi Rob,", "Software Engineer – Logistics AI",
     "RNB Consultancy", None),
    ("taylor.duryea@msg.clrco.com", "Hi Taylor,", "Sr AI Software Engineer",
     "Galloway", None),
    ("lgautier@oneparkjobs.com", "Hello,", "AI-Native Application Software Engineer",
     "One Park Financial", None),
    ("Duong@10xrp.com", "Hi Duong,", None, "10xrp", None),
    ("kelly@pkrhires.com", "Hi Kelly,", "Staff Product Engineer", "PKR Hires", None),
    ("yasmine@yksolutionsllc.com", "Hi Yasmine,", "Principal, AI Solutions",
     "YK Solutions", None),
    ("gary@technicalintegrity.com", "Hi Gary,", None, "Technical Integrity", None),
    ("Juno@twenty80.io", "Hi Juno,", "AI Engineer", "Twenty80", None),
    ("kyle@urrly.com", "Hi Kyle,", "AI Automation Engineer", "Urrly", None),
    ("Hide@thetalentmine.jobs", "Hi Hide,", "Sr. Data Engineer", "The Talent Mine", None),
    ("Cindy@placingit.com", "Hi Cindy,", None, "PlacingIT", None),
    ("Darin@therdrg.com", "Hi Darin,", None, "The DRG", None),
    ("tkellen@irg.co", "Hello,", "Staff Engineer, AI Ops", "AidFinder", None),
    ("rkhan@abidisolutions.com", "Hello,", "AI Data Architect", "Abidi Solutions", None),
    ("schakkouf2212198.hr@mg.thehiretalent.com", "Hello,",
     "Information Technology Applications Analyst", "E Logic", None),
    ("recruitment@tech.gov.sg", "Hello,", None, "GovTech Singapore", None),
    ("recruiting@cresta.ai", "Hello,", "Marketing Engineer (AI Agents)", "Cresta", None),
    ("recruitmentteam@n-ix.com", "Hello,", "Lead AI Engineer", "N-iX", None),
    ("lirizarry@rustbeltresources.com", "Hello,", None, "Rust Belt Resources", None),
    ("rbrazzel@northhilltechnology.com", "Hello,", None, "Northhill Technology", None),
    # custom replies ------------------------------------------------------
    ("jason.concepcion@msg.clrco.com", "Hi Jason,", None, "Origence",
     """Hi Jason,

Thanks for the heads-up that my application for the Staff Software Engineer role at Origence is incomplete.

Could you tell me what's missing? I'll complete it right away.

""" + SIGN + "\n" + SIG),
    ("applications@revelit.com", "Hello,", None, "Revel IT",
     """Hello,

Thank you for reaching out about the Infrastructure Automation role at Revel IT.

To answer your question: I'm an Indian citizen and would require visa sponsorship — I'm open to international remote or sponsorship-supported roles.

Could you share the four questions in one message so I can answer each one precisely?

""" + SIGN + "\n" + SIG),
    ("clearedcareers@theleadingpath.com", "Hello,", None, "The Leading Path Consulting",
     """Hello,

Thank you for checking. I'm an Indian citizen and not currently authorized to work in the US, so I would require visa sponsorship; I also don't hold a TS/SCI clearance.

If a role opens that fits without a clearance requirement, I'd be glad to be considered.

""" + SIGN + "\n" + SIG),
    # 2026-12-17 additions ------------------------------------------------
    ("chris.jensen@blueflag.co", "Hi Christian,",
     "Principal Software Engineer (Cloud and AI Platforms)", "BlueFlag LLP", None),
    ("Opportunities@e.actalentservices.com", "Hello,", None, "Actalent", None),
    ("recruiting@webcreek.com", "Hello,",
     "Mid-Level Full Stack Software Developer (React & Python)", "WebCreek",
     """Hello,

Thank you for the note — I'll complete the WebCreek screening questions for the Mid-Level Full Stack Software Developer (React & Python) role now.

If the form doesn't come through on my side, could you send the link here?

""" + SIGN + "\n" + SIG),
    ("alexander.farr@clera-labs.com", "Hi Alex,", None, "Clera Labs",
     """Hi Alex,

Thanks for reaching out about the Coding Expert / AI Trainer project — I'm interested and will complete the qualification form now.

I look forward to your thoughts after you review it.

""" + SIGN + "\n" + SIG),
    ("candidates@emails.avahr.com", "Hello,", "Integrations Engineer", "Branded Bills",
     """Hello,

Thank you for taking the time to review my application for the Integrations Engineer role at Branded Bills and for letting me know the outcome.

I completely understand — I'd be glad to be considered for roles in future where LLM applications, agent systems or automation engineering are central.

""" + SIGN + "\n" + SIG),
    # 2026-12-18 additions ------------------------------------------------
    ("CnpcUsaCorporation.hr@adp.com", "Hello,", "AI Solutions Architect", "CNPC USA Corp", None),
    ("TerraWorldwideLogisticsLlc.hr@adp.com", "Hello,", "Software Engineer", "Terra Worldwide Logistics", None),
    # 2026-12-18 wave 2 — remaining automated-adjacent human mailboxes ----------
    ("apploi+289637195P+182318@apploi.co", "Hello,", "Head of Product",
     "Marquis Health Consulting Services", None),
    ("jobapplicant@collabera.com", "Hello,", "Full Stack Developer (34343)", "Collabera", None),
    ("apply@nukudo.com", "Hello,", "Forward Deployed Engineer", "Aleph", None),
    ("submissions@mapssg.com", "Hello,", "Remote Senior AI/.NET Engineer", None, None),
    ("recruitinghop@gosnaphop.com", "Hello,", "Full Stack Developer", None, None),
    ("rgomber@northhilltechnology.com", "Hello,", "AI Prompt Engineer", "Northhill Technology", None),
    ("apploi+289194820P+153834@apploi.co", "Hello,", "AI Senior Automation Engineer",
     "Saber Community Support and Development Office", None),
    ("apploi+289183538P+153834@apploi.co", "Hello,", "AI Platform Lead",
     "Saber Community Support and Development Office", None),
    ("assessments@testgorilla.com", "Hello,", None, "DataMap",
     """Hello,

Thank you for the reminder — I'll complete the DataMap assessment.

Could you confirm the deadline if there is one?

""" + SIGN + "\n" + SIG),
    ("pluto@mail.talentpluto.com", "Hello,", None, "Pluto",
     """Hello,

Thanks for the note that my application is incomplete — could you tell me what's missing so I can complete the next steps?

""" + SIGN + "\n" + SIG),
    ("hunter.engineering.hr.team@msg.clrco.com", "Hello,", None, "Hunter Engineering",
     """Hello,

Thank you for taking the time to review my application and for letting me know.

If a role opens at Hunter Engineering that fits my background, I'd be glad to be considered.

""" + SIGN + "\n" + SIG),
    ("eimad@abidisolutions.com", "Hello,", "Machine Learning Engineer I", "Abidi Solutions",
     """Hello,

Thank you for the update on my application for the Machine Learning Engineer I role at Abidi Solutions — I appreciate you taking the time to review it.

I'd be glad to be considered for future roles that fit my background.

""" + SIGN + "\n" + SIG),
    ("Feedback@taskforcetalent.com", "Hello,", None, "Task Force Talent",
     """Hello,

Thank you for taking the time to review my application and for letting me know.

I'd be glad to be considered for future roles that fit my background in AI and automation.

""" + SIGN + "\n" + SIG),
]

def already_sent(conn: sqlite3.Connection, addr: str) -> bool:
    return bool(conn.execute("SELECT 1 FROM send_ledger WHERE to_addr=?", (addr,)).fetchone())


def record(conn: sqlite3.Connection, addr: str, body: str) -> None:
    conn.execute(
        """INSERT INTO send_ledger (decision_id, sent_at, to_addr, thread_id,
                                    gmail_message_id, subject, body_hash)
           VALUES (NULL, ?, ?, '', '', 'courtesy reply', ?)""",
        (time.time(), addr, hashlib.sha256(body.encode()).hexdigest()[:32]))
    conn.commit()


def main() -> int:
    # These historical lists lack approved inbound IDs. Their old click path
    # bypassed the policy engine and could replay uncertain submissions.
    print(f"Review only: {len(TARGETS)} archived templates. Use the guarded inbox workflow.")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
