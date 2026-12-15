"""Resume library: the candidate's multiple resume variants, with ATS text.

The AutoApply project holds several resumes for different target roles:

    ai/       — AI engineer (LLM / agent / full-stack AI)
    client/   — AI solutions consultant (freelance / contract / client work)
    support/  — remote technical support / customer service

Each variant ships in two styles: a "Classic" single-column PDF (ATS-safe)
and a "Visual Profile" design-forward PDF.  The Classic edition is what the
agent attaches by default, because an ATS parsing a PDF wants plain structure.

This module indexes the PDFs, extracts their text (once, cached as .txt), and
picks the resume that best matches a given role/company description.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

# Which role words point at which resume family.
VARIANT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "ai": ("ai", "ml", "machine learning", "llm", "genai", "generative", "agent",
           "agentic", "data scientist", "deep learning", "nlp", "rag", "python",
           "software engineer", "full-stack", "fullstack", "backend", "platform"),
    "client": ("client", "consultant", "consulting", "freelance", "contractor",
               "contract", "solutions", "automation", "fractional", "advisor",
               "pre-sales", "presales", "implement"),
    "support": ("support", "customer", "success", "help desk", "service desk",
                "operations", "technical assistance", "call center", "tier"),
}

STYLE_ATS = "classic"
STYLE_VISUAL = "visual"


@dataclass
class ResumeVariant:
    key: str
    variant: str
    style: str
    path: str
    pages: int
    chars: int
    sha256: str

    @property
    def ats_safe(self) -> bool:
        return self.style == STYLE_ATS

    def label(self) -> str:
        return f"{self.variant}/{self.style}"


def _style_from_name(name: str) -> str:
    n = name.lower()
    if "visual" in n or "capability" in n:
        return STYLE_VISUAL
    return STYLE_ATS


def _extract_text(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:  # pragma: no cover - optional dependency
        return ""
    try:
        r = PdfReader(str(path))
        return "\n".join((pg.extract_text() or "") for pg in r.pages)
    except Exception:  # noqa: BLE001 - a corrupt PDF must not kill the agent
        return ""


class ResumeLibrary:
    def __init__(self, resume_dir: str | Path):
        self.root = Path(resume_dir)
        self._variants: list[ResumeVariant] = []
        self._texts: dict[str, str] = {}
        self._scan()

    # ------------------------------------------------------------------ scan
    def _scan(self) -> None:
        if not self.root.exists():
            return
        for pdf in sorted(self.root.rglob("*.pdf")):
            if pdf.name.startswith("."):
                continue
            variant = pdf.parent.name if pdf.parent != self.root else "general"
            data = pdf.read_bytes()
            self._variants.append(
                ResumeVariant(
                    key=f"{variant}/{_style_from_name(pdf.name)}",
                    variant=variant,
                    style=_style_from_name(pdf.name),
                    path=str(pdf),
                    pages=0,
                    chars=0,
                    sha256=hashlib.sha256(data).hexdigest()[:16],
                )
            )

    # ------------------------------------------------------------------ text
    def text_for(self, key: str) -> str:
        if key in self._texts:
            return self._texts[key]
        v = self.by_key(key)
        if not v:
            return ""
        txt = _extract_text(Path(v.path))
        self._texts[key] = txt
        return txt

    def by_key(self, key: str) -> ResumeVariant | None:
        for v in self._variants:
            if v.key == key:
                return v
        return None

    def variants(self) -> list[ResumeVariant]:
        return list(self._variants)

    def families(self) -> list[str]:
        return sorted({v.variant for v in self._variants})

    # -------------------------------------------------------------- selection
    def score(self, variant: ResumeVariant, text: str) -> float:
        t = (text or "").lower()
        if not t:
            return 0.0
        words = VARIANT_KEYWORDS.get(variant.variant, ())
        hits = sum(1 for w in words if re.search(rf"\b{re.escape(w)}\b", t))
        return float(hits) + (0.5 if variant.ats_safe else 0.0)

    def select(self, role_text: str, prefer_ats: bool = True) -> ResumeVariant | None:
        """Pick the best resume for a role/company description.

        Falls back to the ATS-safe AI resume when nothing scores, because that
        is the candidate's primary profile.
        """
        if not self._variants:
            return None
        scored = [(self.score(v, role_text), v) for v in self._variants]
        if prefer_ats:
            ats = [s for s in scored if s[1].ats_safe]
            if ats:
                scored = ats
        scored.sort(key=lambda s: (-s[0], s[1].key))
        best_score, best = scored[0]
        if best_score <= 0:
            for v in self._variants:
                if v.variant == "ai" and v.ats_safe:
                    return v
            return best
        return best

    # ------------------------------------------------------------------ ATS
    def ats_text(self, key: str) -> str:
        """Plain-text, single column rendering suitable for ATS pasting."""
        raw = self.text_for(key)
        if not raw:
            return ""
        lines = [ln.strip() for ln in raw.splitlines()]
        lines = [ln for ln in lines if ln]
        return "\n".join(lines)

    def write_ats_copies(self, out_dir: str | Path) -> list[str]:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        written = []
        for v in self._variants:
            txt = self.ats_text(v.key)
            if not txt:
                continue
            target = out / f"{v.variant}_{v.style}.txt"
            target.write_text(txt, encoding="utf-8")
            written.append(str(target))
        return written

    def manifest(self) -> list[dict]:
        rows = []
        for v in self._variants:
            txt = self.text_for(v.key)
            d = asdict(v)
            d["chars"] = len(txt)
            d["ats_safe"] = v.ats_safe
            rows.append(d)
        return rows

    def save_manifest(self, path: str | Path) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.manifest(), indent=2), encoding="utf-8")
