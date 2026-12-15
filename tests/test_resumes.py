"""Resume library: variants, ATS text and role-based selection."""

from __future__ import annotations

from pathlib import Path

import pytest

from gmail_handler.config import load_config
from gmail_handler.resumes import ResumeLibrary

CFG = load_config()
RESUME_DIR = Path(CFG.get("paths.resume_dir", ""))

pytestmark = pytest.mark.skipif(
    not RESUME_DIR.exists(), reason="AutoApply resume directory not present"
)


@pytest.fixture(scope="module")
def lib() -> ResumeLibrary:
    return ResumeLibrary(RESUME_DIR)


def test_finds_all_variants(lib):
    assert len(lib.variants()) >= 3
    assert {"ai", "client", "support"}.issubset(set(lib.families()))


def test_every_family_has_an_ats_safe_classic(lib):
    for fam in lib.families():
        ats = [v for v in lib.variants() if v.variant == fam and v.ats_safe]
        assert ats, f"{fam} has no ATS-safe classic resume"


def test_classic_is_marked_ats_safe_and_visual_is_not(lib):
    for v in lib.variants():
        assert v.ats_safe == (v.style == "classic")


def test_text_extraction_yields_content(lib):
    for v in lib.variants():
        txt = lib.text_for(v.key)
        assert len(txt) > 500, f"{v.key} extracted only {len(txt)} chars"
        assert "KAZI" in txt.upper()


def test_selection_matches_the_role(lib):
    assert lib.select("Senior AI Engineer, LLM agents").variant == "ai"
    assert lib.select("Remote Customer Support Specialist").variant == "support"
    assert lib.select("AI Automation Consultant for a startup").variant == "client"


def test_selection_prefers_ats_safe(lib):
    pick = lib.select("AI Engineer")
    assert pick is not None and pick.ats_safe


def test_empty_role_falls_back_to_primary_resume(lib):
    pick = lib.select("")
    assert pick is not None
    assert pick.variant == "ai"


def test_ats_text_is_single_column_plain_text(lib):
    txt = lib.ats_text("ai/classic")
    assert txt
    assert "\t" not in txt
    assert all(len(ln) <= 400 for ln in txt.splitlines())


def test_write_ats_copies_and_manifest(lib, tmp_path):
    written = lib.write_ats_copies(tmp_path / "ats")
    assert len(written) == len(lib.variants())
    for path in written:
        assert Path(path).exists() and Path(path).stat().st_size > 500

    manifest_path = tmp_path / "manifest.json"
    lib.save_manifest(manifest_path)
    import json
    rows = json.loads(manifest_path.read_text())
    assert len(rows) == len(lib.variants())
    assert all({"key", "variant", "style", "chars", "ats_safe"} <= set(r) for r in rows)
