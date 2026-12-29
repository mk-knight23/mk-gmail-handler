"""Sync the shared knowledge base from MK AutoApply into this repo.

Both products read the same facts about the candidate (profile, answer bank,
resumes).  This repo keeps a vendored copy in `knowledge/` so it is
self-contained; run this script whenever AutoApply's knowledge changes.

    ./.venv/bin/python scripts/setup/sync_knowledge.py
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from gmail_handler.config import load_config  # noqa: E402

FILES = ("profile.json", "answers.json")


def main() -> int:
    cfg = load_config()
    src = Path(cfg.get("paths.autoapply_dir", "/Users/mkazi/.mk-autoapply-live"))
    dst = ROOT / "knowledge"
    dst.mkdir(parents=True, exist_ok=True)

    copied = 0
    for name in FILES:
        s = src / name
        if s.exists():
            shutil.copy2(s, dst / name)
            copied += 1
            print(f"synced {name}")

    s_res = src / "resumes"
    if s_res.exists():
        if (dst / "resumes").exists():
            shutil.rmtree(dst / "resumes")
        shutil.copytree(s_res, dst / "resumes")
        slides = [p for p in (dst / "resumes").rglob(".DS_Store")]
        for p in slides:
            p.unlink()
        copied += 1
        print("synced resumes/")

    print(f"knowledge synced from {src} -> {dst} ({copied} items)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
