"""Follow-up replies: conversations where the recruiter wrote AGAIN after our last reply.

These addresses are already in send_ledger (we answered them once), so the
courtesy_batch skip-check does not apply — each entry here targets a brand-new
inbound message that came after our previous reply.

    ./.venv/bin/python scripts/ops/followup_batch.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from courtesy_batch import SIG, SIGN  # noqa: E402

TARGETS = [
    ("Meriam@thefrenchsourcer.com", """Hi Meriam,

Thank you for the update and for reviewing my application for the Senior Platform Engineer role — I appreciate you taking the time to explain.

I'd be glad to stay in touch. I'll keep an eye on jobs.thefrenchsourcer.com, and if a role opens that matches LLM applications, agent systems or platform engineering, I'd welcome the chance to be considered.

""" + SIGN + "\n" + SIG),

    ("applications@revelit.com", """Hello,

Thank you for the note. Here are the four answers:

1. Yes — I do require sponsorship to work in the U.S.
2. Pune, India (IST).
3. Yes, open to relocating with visa sponsorship.
4. Email works best for me for now.

""" + SIGN + "\n" + SIG),

    ("jbermudez@scaledcognition.com", """Hi Jael,

Thanks for letting me know — I appreciate you closing the loop.

If something opens at Scaled Cognition that leans on LLM applications, agent systems or automation engineering, I'd be glad to be considered.

""" + SIGN + "\n" + SIG),

    ("lirizarry@rustbeltresources.com", """Hello,

Thank you for taking the time to review my application — I appreciate the courteous update.

I'd be glad to stay in touch for future AI/ML engineering roles.

""" + SIGN + "\n" + SIG),

    ("katie.lange@protem.pro", """Hi Katie,

Thanks for the update — I appreciate you letting me know.

If a similar role opens on your side, I'd be glad to be considered.

""" + SIGN + "\n" + SIG),

    ("rob@rnb-consultancy.com", """Hi Rob,

Thanks for confirming — glad to have applications in for the Founding Engineer (Full-Stack) – SMB AI Agents role and the other RNB roles.

I'm an AI engineer working on LLM applications, agent systems and automation engineering, and remain keen on the Founding Engineer AI Agents positions.

""" + SIGN + "\n" + SIG),

    ("vardhan@scisolutionsglobal.com", """Hi Vardhan,

Thanks for reaching out. I'm based in Pune, India (IST) and I would require visa sponsorship.

My updated profile and resume are at https://mkazi.live/ — happy to send the resume file on request.

""" + SIGN + "\n" + SIG),
]


def main() -> int:
    print(f"Review only: {len(TARGETS)} archived follow-ups. Use the guarded inbox workflow.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
