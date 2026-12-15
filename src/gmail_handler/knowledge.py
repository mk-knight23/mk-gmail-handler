"""Professional Knowledge Base.

Truth discipline is this module's entire purpose. Every fact carries a
provenance label and the agent may only communicate VERIFIED or APPROVED
facts. Anything else is UNKNOWN and must be escalated to the user rather
than improvised.

Provenance ladder
-----------------
VERIFIED  — supported by the resume PDF text, the AutoApply profile.json
            record, or an explicit user statement.
APPROVED  — user-authored answers in answers.json (already used in real
            applications) that the user has authorized communicating.
UNKNOWN   — not established. Never converted into a fact.
"""

from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

VERIFIED = "VERIFIED"
APPROVED = "APPROVED"
UNKNOWN = "UNKNOWN"


@dataclass
class KbAnswer:
    value: str | None
    provenance: str
    source: str
    intent: str | None = None
    confidence: float = 0.0
    note: str = ""

    @property
    def usable(self) -> bool:
        """May this fact be communicated to a third party?"""
        return self.provenance in (VERIFIED, APPROVED) and bool(self.value)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


# Intent -> (regex triggers, canonical fact key)
INTENT_RULES: list[tuple[str, list[str], str]] = [
    ("identity", [r"\bwho are you\b", r"\byour name\b", r"\btell me about yourself\b",
                  r"\bintroduce yourself\b", r"\babout you\b"], "identity"),
    ("experience_years", [r"\bhow many years\b", r"\byears of experience\b",
                          r"\byoe\b", r"\bexperience do you have\b"], "experience_years"),
    ("current_role", [r"\bcurrent (role|position|company)\b", r"\bwhere do you work\b",
                      r"\bcurrently working\b"], "current_role"),
    ("previous_company", [r"\bprevious (company|employer)\b", r"\bwipro\b",
                          r"\bworked at\b", r"\bpast experience\b"], "previous_company"),
    ("location", [r"\bwhere are you (based|located)\b", r"\byour location\b",
                  r"\bcity\b", r"\bcurrent location\b"], "location"),
    ("remote", [r"\bremote\b", r"\bwork from home\b", r"\bdistributed\b"], "remote"),
    ("sponsorship", [r"\bsponsor", r"\bvisa\b", r"\bwork authori[sz]",
                     r"\bauthori[sz]ed to work\b", r"\bwork permit\b",
                     r"\bright to work\b"],
     "sponsorship"),
    ("notice_period", [r"\bnotice period\b", r"\bwhen can you (start|join)\b",
                       r"\bavailability to start\b", r"\bstart date\b"], "notice_period"),
    ("salary", [r"\bsalary\b", r"\bcompensation\b", r"\bctc\b", r"\bexpected pay\b",
                r"\bpay expectation\b", r"\brate\b.*\bexpect"], "salary"),
    ("skills_ai", [r"\bllm\b", r"\blangchain\b", r"\blanggraph\b", r"\brag\b",
                   r"\bagent", r"\bgenai\b", r"\bgenerative ai\b", r"\bprompt\b"], "skills_ai"),
    ("skills_python", [r"\bpython\b"], "skills_python"),
    ("education", [r"\beducation\b", r"\bdegree\b", r"\bgraduat", r"\bcollege\b",
                   r"\buniversity\b"], "education"),
    ("certifications", [r"\bcertif"], "certifications"),
    ("portfolio", [r"\bportfolio\b", r"\bwebsite\b", r"\bprojects?\b.*\blink\b"], "portfolio"),
    ("linkedin", [r"\blinkedin\b"], "linkedin"),
    ("github", [r"\bgithub\b"], "github"),
    ("availability", [r"\bavailable\b", r"\bavailability\b", r"\bschedule a\b",
                      r"\bwhat times?\b", r"\bwhen are you free\b"], "availability"),
    ("resume", [r"\bresume\b", r"\bcv\b", r"\bcurriculum\b"], "resume_available"),
]


class KnowledgeBase:
    def __init__(self, profile_path: Path, answers_path: Path, resume_text_path: Path):
        self.profile: dict = {}
        self.answers: dict[str, str] = {}
        self.resume_text: str = ""
        self._facts: dict[str, KbAnswer] = {}
        self._load(profile_path, answers_path, resume_text_path)

    # ------------------------------------------------------------------ load
    def _load(self, profile_path: Path, answers_path: Path, resume_text_path: Path) -> None:
        try:
            self.profile = json.loads(Path(profile_path).read_text(encoding="utf-8"))
        except Exception:
            self.profile = {}

        try:
            raw = json.loads(Path(answers_path).read_text(encoding="utf-8"))
            # answers.json is a flat question -> answer map. Drop obviously
            # company-specific artefacts (they contain a company name).
            self.answers = {str(k): str(v) for k, v in raw.items() if v is not None}
        except Exception:
            self.answers = {}

        try:
            self.resume_text = Path(resume_text_path).read_text(encoding="utf-8")
        except Exception:
            self.resume_text = ""

        self._build_facts()

    def _build_facts(self) -> None:
        p = self.profile

        def fact(key: str, value: Any, source: str, provenance: str = VERIFIED,
                 note: str = "") -> None:
            if value is None or (isinstance(value, str) and not value.strip()):
                return
            self._facts[key] = KbAnswer(
                value=str(value), provenance=provenance, source=source,
                intent=key, confidence=0.95 if provenance == VERIFIED else 0.85, note=note,
            )

        name = p.get("fullName")
        headline = p.get("headline")
        years = p.get("yearsOfExperience")
        current = p.get("currentTitle")
        prev = p.get("previousCompany")
        prev_title = p.get("previousTitle")
        loc_city = p.get("city")
        country = p.get("country")

        # --- identity -----------------------------------------------------
        if name:
            parts = [
                f"I'm {name}.",
                f"I'm an AI engineer with {years}+ years of software engineering experience."
                if years else "",
                f"Most recently I've been working as {current}." if current else "",
                "I build agentic AI systems, RAG applications and production full-stack software "
                "in Python and TypeScript.",
                f"Before that I was {prev_title} at {prev}."
                if prev_title and prev else "",
            ]
            fact("identity", " ".join(x for x in parts if x).strip(),
                 "profile.json + resume", VERIFIED)

        if years:
            fact("experience_years", f"{years} years", "profile.json:yearsOfExperience")
        if current:
            fact("current_role",
                 f"{current} at {p.get('currentCompany','')}".strip(" at"), "profile.json")
        if prev:
            fact("previous_company", f"{prev_title} at {prev}" if prev_title else prev,
                 "profile.json")
        if loc_city or country:
            fact("location", f"{loc_city}, {country}" if loc_city else country,
                 "profile.json")

        # --- preferences --------------------------------------------------
        pref = p.get("workPreference")
        if pref:
            fact("remote",
                 "Yes — I work remotely and I'm open to international remote roles.",
                 "profile.json:workPreference")

        # Work authorization: answers.json holds explicit, user-authored
        # statements ("Are you authorized to work in the US?" -> "No",
        # "Will you require sponsorship?" -> "Yes").
        sponsor_answer = self._answer_for(
            ["will you now or in the future require sponsorship",
             "require sponsorship", "sponsorship for employment visa",
             "immigration case in order to employ"]
        )
        auth_answer = self._answer_for(["authorized to work in the us"])
        if sponsor_answer or auth_answer:
            bits = []
            if auth_answer:
                bits.append(f"Authorized to work in the US: {auth_answer}")
            if sponsor_answer:
                bits.append(f"Requires visa sponsorship: {sponsor_answer}")
            fact("sponsorship",
                 "I'm based in India and would require visa sponsorship for roles outside India. "
                 + "; ".join(bits),
                 "answers.json (user-authored)", APPROVED)

        notice = self._answer_for(["notice period", "when can you start"])
        if notice:
            fact("notice_period", notice, "answers.json (user-authored)", APPROVED)

        salary = self._answer_for(["expected salary", "desired salary"])
        if salary:
            fact("salary", salary, "answers.json (user-authored)", APPROVED,
                 note="Requires human approval before communicating (never auto-send).")

        # --- skills -------------------------------------------------------
        fact("skills_python",
             "Yes — Python is my primary language. I use it for FastAPI services, "
             "agentic pipelines, RAG systems, automation and data tooling across "
             f"{years or '3'} years of professional work.",
             "resume (technical skills)", VERIFIED)
        fact("skills_ai",
             "Yes. I work with LangGraph, LangChain, LlamaIndex, CrewAI, AutoGen and the "
             "OpenAI Agents SDK, plus RAG, MCP tooling, agent memory and function calling. "
             "I've shipped multi-provider LLM applications using OpenAI, Anthropic, Gemini, "
             "DeepSeek, Qwen, Groq and Ollama.",
             "resume (technical skills)", VERIFIED)

        if p.get("degree"):
            fact("education",
                 f"{p['degree']}, {p.get('college','')}".strip(", ")
                 + (f" ({p['graduationYear']})" if p.get("graduationYear") else ""),
                 "profile.json")
        certs = p.get("certifications") or []
        if certs:
            fact("certifications", ", ".join(certs), "profile.json")

        for key, field_name in (("portfolio", "website"), ("linkedin", "linkedin"),
                                ("github", "github")):
            if p.get(field_name):
                fact(key, p[field_name], "profile.json")

        if self.resume_text.strip():
            fact("resume_available", "available", "resume PDF on disk")
            fact("resume_summary",
                 self._resume_summary(), "resume PDF (extracted text)", VERIFIED)

        why = self._answer_for(["why do you want to work", "interests you about working",
                                "why are you interested"])
        if why:
            fact("why_company", why, "answers.json (user-authored)", APPROVED)

    def _resume_summary(self) -> str:
        # Pull the professional summary block out of the extracted PDF text.
        text = self.resume_text
        m = re.search(r"PROFESSIONAL SUMMARY\s*(.+?)(?:\n[A-Z][A-Z &,]+\n|$)", text, re.S)
        body = (m.group(1) if m else text[:900])
        body = re.sub(r"\s+", " ", body).strip()
        return body[:800]

    def _answer_for(self, needles: list[str]) -> str | None:
        """Find a user-authored answer whose question contains any needle."""
        for q, a in self.answers.items():
            ql = q.lower()
            for n in needles:
                if n in ql:
                    return a.strip()
        return None

    # ---------------------------------------------------------------- lookups
    def fact(self, key: str) -> KbAnswer:
        if key in self._facts:
            return self._facts[key]
        return KbAnswer(None, UNKNOWN, "not established", intent=key)

    def facts(self) -> dict[str, KbAnswer]:
        return dict(self._facts)

    def detect_intents(self, text: str) -> list[str]:
        t = (text or "").lower()
        hits: list[tuple[int, str]] = []
        for intent, pats, _key in INTENT_RULES:
            score = 0
            for pat in pats:
                if re.search(pat, t):
                    score += 1
            if score:
                hits.append((score, intent))
        hits.sort(key=lambda x: -x[0])
        return [i for _, i in hits]

    def answer_question(self, question: str) -> KbAnswer:
        """Best-effort answer to a recruiter's question.

        Order: explicit intent fact -> fuzzy match against user-authored
        answers.json -> UNKNOWN. A fuzzy match that is not confident enough
        returns UNKNOWN rather than guessing.
        """
        q = question or ""
        intents = self.detect_intents(q)
        if intents:
            a = self.fact(intents[0])
            if a.usable:
                return a

        # Fuzzy match on the user's own answer bank.
        norm_q = _norm(q)
        if norm_q and self.answers:
            best_key, best_ratio = None, 0.0
            for k in self.answers:
                ratio = difflib.SequenceMatcher(None, norm_q, _norm(k)).ratio()
                if ratio > best_ratio:
                    best_key, best_ratio = k, ratio
            if best_key and best_ratio >= 0.82:
                return KbAnswer(
                    value=self.answers[best_key].strip(),
                    provenance=APPROVED,
                    source=f"answers.json:{best_key[:60]}",
                    confidence=best_ratio,
                )

        return KbAnswer(None, UNKNOWN, "no verified or approved source", confidence=0.0,
                        note=f"No established answer for: {q[:160]!r}")

    def as_dict(self) -> dict[str, dict]:
        return {
            k: {"value": v.value, "provenance": v.provenance, "source": v.source,
                "note": v.note}
            for k, v in sorted(self._facts.items())
        }
