"""Build the resume library artifacts: ATS text copies + manifest.

Reads the resume PDFs from the AutoApply project (read-only) and writes
plain-text, ATS-friendly renderings plus a manifest into data/resumes/.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from gmail_handler.config import load_config  # noqa: E402
from gmail_handler.resumes import ResumeLibrary  # noqa: E402


def main() -> int:
    cfg = load_config()
    resume_dir = cfg.get("paths.resume_dir")
    lib = ResumeLibrary(resume_dir)
    print(f"resume dir: {resume_dir}")
    print(f"variants found: {len(lib.variants())}  families: {', '.join(lib.families())}")

    written = lib.write_ats_copies(ROOT / "data" / "resumes" / "ats")
    lib.save_manifest(ROOT / "data" / "resumes" / "manifest.json")

    print(f"ATS text copies written: {len(written)}")
    for row in lib.manifest():
        print(f"  {row['library_key'] if 'library_key' in row else row['key']:<16} "
              f"{row['chars']:>5} chars  ats_safe={row['ats_safe']}  {Path(row['path']).name}")

    # smoke-test the selector
    for probe in ("Senior AI Engineer, LLM agents", "Remote Customer Support Specialist",
                  "AI Automation Consultant for a startup"):
        pick = lib.select(probe)
        print(f"select({probe[:38]!r}) -> {pick.key if pick else 'NONE'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
