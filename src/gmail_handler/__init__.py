"""MK Gmail Handler — the recruitment communication agent.

An autonomous recruitment-email agent that sits downstream of the existing
MK AutoApply system: it watches Gmail for recruiter communication, classifies
it, matches it to a submitted application, and handles routine correspondence
under a strict permission policy.
"""

from pathlib import Path as _Path


def _read_version() -> str:
    for cand in (_Path(__file__).resolve().parents[2] / "VERSION",
                 _Path(__file__).resolve().parents[2] / "src" / "VERSION"):
        try:
            v = cand.read_text(encoding="utf-8").strip()
            if v:
                return v
        except OSError:
            pass
    return "1.0.68"


__version__ = _read_version()
